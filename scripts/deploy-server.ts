import { spawn, spawnSync } from 'node:child_process'
import { createReadStream, existsSync, readFileSync } from 'node:fs'
import path from 'node:path'

import { Client } from 'ssh2'

/**
 * 一条命令部署：本地构建镜像 → 推阿里云 ACR → 服务器拉取并重启。
 * 详见 README.deploy.md。首次上云（ACR 仓库、Tunnel hostname、/opt/dida365 的 env）必须先手工做完。
 *
 * 用法：pnpm deploy:serve
 *   = tsx --env-file=scripts/.env.deploy scripts/deploy-server.ts
 *
 * 设计要点：服务器**不构建**（2核2G 还有其它服务常驻，vite build 会 OOM），
 * 只 pull 成品镜像；所以这个脚本必须在你本地（Docker Desktop 已启动）跑。
 */

// —— 环境变量（scripts/.env.deploy，模板 scripts/.env.deploy.example）——
function requireEnv(name: string, fallback?: string): string {
  const value = process.env[name]?.trim() || fallback?.trim()
  if (!value) {
    throw new Error(
      `缺少环境变量 ${name}，请在 scripts/.env.deploy 中填写（模板：scripts/.env.deploy.example）`,
    )
  }
  return value
}

const ACR_REGISTRY = requireEnv('ACR_REGISTRY')
const ACR_NAMESPACE = requireEnv('ACR_NAMESPACE')
const ACR_USERNAME = requireEnv('ACR_USERNAME')
const ACR_PASSWORD = requireEnv('ACR_PASSWORD')
const IMAGE_NAME = requireEnv('IMAGE_NAME', 'dida365-app')
const TAG_PREFIX = requireEnv('IMAGE_TAG_PREFIX', 'v1')

const SSH_HOST = requireEnv('SSH_HOST')
const SSH_USER = requireEnv('SSH_USER')
const SSH_PORT = Number(requireEnv('SSH_PORT', '22'))
const REMOTE_DIR = requireEnv('REMOTE_DIR', '/opt/dida365')

// 认证二选一：密码，或私钥文件路径（用 key 时 SSH_PASSWORD 留空）
const SSH_PASSWORD = process.env.SSH_PASSWORD?.trim() ?? ''
const SSH_KEY_PATH = process.env.SSH_KEY_PATH?.trim() ?? ''

// —— 本地待上传的三个文件（deploy/ 是唯一真相，服务器上别手改）——
const DEPLOY_DIR = path.resolve(process.cwd(), 'deploy')
const COMPOSE_FILE = path.join(DEPLOY_DIR, 'docker-compose.yml')
const ENV_FILE = path.join(DEPLOY_DIR, '.env')
const ENV_PROD_FILE = path.join(DEPLOY_DIR, '.env.prod')

const repoRoot = process.cwd()

function log(msg: string): void {
  console.log(`\n\x1b[36m==>\x1b[0m ${msg}`)
}

function preflight(): void {
  if (!SSH_PASSWORD && !SSH_KEY_PATH) {
    throw new Error('SSH_PASSWORD 与 SSH_KEY_PATH 至少填一个（scripts/.env.deploy）')
  }
  if (SSH_KEY_PATH && !existsSync(SSH_KEY_PATH)) {
    throw new Error(`SSH_KEY_PATH 指向的私钥不存在：${SSH_KEY_PATH}`)
  }
  const missing = [COMPOSE_FILE, ENV_FILE, ENV_PROD_FILE].filter((file) => !existsSync(file))
  if (missing.length > 0) {
    throw new Error(
      `deploy/ 下缺少文件：\n${missing.map((f) => `  - ${f}`).join('\n')}\n` +
        '请按 README.deploy.md 第 2 节，从 .env.example / .env.prod.example 复制并填写。',
    )
  }
}

/** Docker 守护进程没启动时，spawn 的报错信息五花八门，这里统一识别。 */
function isDockerNotRunning(output: string): boolean {
  return /error during connect|cannot connect to the Docker daemon|Is the docker daemon running|dockerDesktopLinuxEngine|The system cannot find the file specified/i.test(
    output,
  )
}

/**
 * 执行可能很耗时的外部命令（build/push），输出实时透传。
 * 只在内存里留末尾一小段，用于失败时判定 Docker 是否没启动。
 */
function run(cmd: string, args: string[]): Promise<void> {
  log([cmd, ...args].join(' '))
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, {
      cwd: repoRoot,
      stdio: ['inherit', 'pipe', 'pipe'],
      shell: process.platform === 'win32',
    })

    const MAX_TAIL = 20_000
    let tail = ''
    const collect = (chunk: Buffer, out: NodeJS.WriteStream): void => {
      out.write(chunk)
      tail = (tail + chunk.toString()).slice(-MAX_TAIL)
    }
    child.stdout?.on('data', (chunk: Buffer) => collect(chunk, process.stdout))
    child.stderr?.on('data', (chunk: Buffer) => collect(chunk, process.stderr))

    child.on('error', reject)
    child.on('close', (code) => {
      if (code === 0) return resolve()
      if (cmd === 'docker' && isDockerNotRunning(tail)) {
        return reject(
          new Error(
            `Docker 环境未就绪，请先启动本地 Docker Desktop，确认引擎正常后重试。\n原始错误：${tail}`,
          ),
        )
      }
      reject(new Error(`命令失败（退出码 ${code}）：${cmd} ${args.join(' ')}\n${tail}`))
    })
  })
}

/** 取最后一条提交的短哈希，拼成唯一 tag，便于回滚。 */
function gitShortHash(): string {
  const result = spawnSync('git', ['rev-parse', '--short', 'HEAD'], {
    cwd: repoRoot,
    encoding: 'utf8',
  })
  if (result.status !== 0) {
    throw new Error('无法获取 git 短哈希，请确认在 git 仓库根目录运行。')
  }
  return result.stdout.trim()
}

/**
 * 把 deploy/.env 里的 APP_IMAGE 改成本次新 tag（只用于上传，不回写本地文件）。
 * 服务器上的 .env 因此永远指向"当前这次部署的镜像"，回滚就是改这一行。
 */
function buildRemoteEnv(newImageRef: string): string {
  const original = readFileSync(ENV_FILE, 'utf8')
  const lines = original.split(/\r?\n/).map((line) => {
    if (/^\s*APP_IMAGE\s*=/.test(line)) return `APP_IMAGE=${newImageRef}`
    return line
  })
  const content = lines.join('\n')
  if (!content.includes(`APP_IMAGE=${newImageRef}`)) {
    throw new Error(`${ENV_FILE} 里没有 APP_IMAGE 行，无法注入镜像地址。参考 .env.example 补上。`)
  }
  return content
}

function sshConnect(): Promise<Client> {
  return new Promise((resolve, reject) => {
    const conn = new Client()
    conn
      .on('ready', () => resolve(conn))
      .on('error', reject)
      .connect({
        host: SSH_HOST,
        port: SSH_PORT,
        username: SSH_USER,
        ...(SSH_KEY_PATH ? { privateKey: readFileSync(SSH_KEY_PATH) } : { password: SSH_PASSWORD }),
        readyTimeout: 30_000,
      })
  })
}

function sftpPutFile(conn: Client, localPath: string, remotePath: string): Promise<void> {
  return new Promise((resolve, reject) => {
    conn.sftp((err, sftp) => {
      if (err) return reject(err)
      const input = createReadStream(localPath)
      const stream = sftp
        .createWriteStream(remotePath, { flags: 'w', mode: 0o600 })
        .on('close', () => resolve())
        .on('error', reject)
      input.on('error', reject).pipe(stream)
    })
  })
}

/** 用内存里的字符串写远端文件（改写后的 .env）。 */
function sftpPutContent(conn: Client, content: string, remotePath: string): Promise<void> {
  return new Promise((resolve, reject) => {
    conn.sftp((err, sftp) => {
      if (err) return reject(err)
      const stream = sftp
        .createWriteStream(remotePath, { flags: 'w', mode: 0o600 })
        .on('close', () => resolve())
        .on('error', reject)
      stream.end(content)
    })
  })
}

/**
 * 在服务器上跑一条命令。passwordForStdin 会写进命令的 stdin，
 * 供 `docker login --password-stdin` 使用，避免密码落到命令行与 history 里。
 */
function sshExec(conn: Client, command: string, passwordForStdin?: string): Promise<void> {
  return new Promise((resolve, reject) => {
    conn.exec(command, (err, stream) => {
      if (err) return reject(err)
      let stderr = ''
      stream
        .on('data', (data: Buffer) => process.stdout.write(data.toString()))
        .on('stderr', (data: Buffer) => {
          const text = data.toString()
          process.stderr.write(text)
          stderr += text
        })
        .on('close', (code: number | null) => {
          if (code === 0) return resolve()
          reject(new Error(`远端命令失败（退出码 ${code}）：${command}\n${stderr}`))
        })
      if (passwordForStdin !== undefined) {
        stream.end(`${passwordForStdin}\n`)
      }
    })
  })
}

/**
 * 删掉服务器上同仓库前缀、但不是当前 tag 的旧镜像，只保留正在用的这个。
 * 云端 ACR 的历史 tag 全部保留，回滚时照旧可拉。
 * 末尾 `|| true`：单条 docker rmi 失败（旧 tag 仍被已停止容器占用）不影响部署结果。
 */
function buildCleanupCommand(keepImageRef: string): string {
  const prefix = `${ACR_REGISTRY}/${ACR_NAMESPACE}/${IMAGE_NAME}:`
  // grep -F 固定字符串匹配（前缀里的 . 不当正则），grep -Fvx 整行精确排除要保留的镜像
  return (
    `docker images --format '{{.Repository}}:{{.Tag}}'` +
    ` | grep -F '${prefix}'` +
    ` | grep -Fvx '${keepImageRef}'` +
    ` | xargs -r -n1 docker rmi || true`
  )
}

async function main(): Promise<void> {
  preflight()

  const shortHash = gitShortHash()
  const tag = `${TAG_PREFIX}-${shortHash}`
  const remoteImageRef = `${ACR_REGISTRY}/${ACR_NAMESPACE}/${IMAGE_NAME}:${tag}`
  const localImageRef = `${IMAGE_NAME}:local`

  log(`本次镜像 tag：${tag}`)
  log(`远端引用：${remoteImageRef}`)

  // 1. 本地构建 linux/amd64（服务器是 x86；在 arm 机器上构建必须显式指定平台）
  const buildArgs = ['build', '--platform', 'linux/amd64', '-f', 'Dockerfile', '-t', localImageRef]
  // 国内拉 PyPI 慢时，可在本地环境里设 PIP_INDEX_URL 透传进构建
  const pipIndex = process.env.PIP_INDEX_URL?.trim()
  if (pipIndex) buildArgs.push('--build-arg', `PIP_INDEX_URL=${pipIndex}`)
  buildArgs.push('.')
  await run('docker', buildArgs)

  // 2. 打 tag
  await run('docker', ['tag', localImageRef, remoteImageRef])

  // 3. 本地登录 ACR（密码走 stdin）
  log('docker login（本地）')
  const localLogin = spawnSync(
    'docker',
    ['login', '--username', ACR_USERNAME, '--password-stdin', ACR_REGISTRY],
    { input: ACR_PASSWORD, encoding: 'utf8', shell: process.platform === 'win32' },
  )
  if (localLogin.status !== 0) {
    const output = [localLogin.stdout, localLogin.stderr].filter(Boolean).join('\n').trim()
    if (isDockerNotRunning(output)) {
      throw new Error(`Docker 环境未就绪，请先启动 Docker Desktop。\n原始错误：${output}`)
    }
    throw new Error(`本地 docker login 失败：${output}`)
  }

  // 4. 推送
  await run('docker', ['push', remoteImageRef])

  // 5-8. 连服务器：传文件 → 登录 → pull → up
  log(`SSH 连接 ${SSH_USER}@${SSH_HOST}:${SSH_PORT}`)
  const conn = await sshConnect()
  try {
    const remoteEnvContent = buildRemoteEnv(remoteImageRef)

    log(`上传 docker-compose.yml / .env.prod / .env 到 ${REMOTE_DIR}`)
    await sshExec(conn, `mkdir -p '${REMOTE_DIR}'`)
    await sftpPutFile(conn, COMPOSE_FILE, `${REMOTE_DIR}/docker-compose.yml`)
    await sftpPutFile(conn, ENV_PROD_FILE, `${REMOTE_DIR}/.env.prod`)
    await sftpPutContent(conn, remoteEnvContent, `${REMOTE_DIR}/.env`)

    log('docker login（服务器）')
    await sshExec(
      conn,
      `docker login --username='${ACR_USERNAME}' --password-stdin '${ACR_REGISTRY}'`,
      ACR_PASSWORD,
    )

    log(`docker compose pull && up -d（目录：${REMOTE_DIR}）`)
    await sshExec(conn, `cd '${REMOTE_DIR}' && docker compose pull && docker compose up -d`)

    log('清理服务器本地旧镜像（只留当前 tag）')
    await sshExec(conn, buildCleanupCommand(remoteImageRef))
    await sshExec(
      conn,
      `docker images | grep '${ACR_REGISTRY}/${ACR_NAMESPACE}/${IMAGE_NAME}' || true`,
    )

    log('容器状态')
    await sshExec(conn, `cd '${REMOTE_DIR}' && docker compose ps`)

    // 健康探测不判定部署失败：定时任务/首次同步可能让它慢一点，日志里有真相
    log('健康检查（30 秒内轮询 /api/health，失败只提示不报错）')
    await sshExec(
      conn,
      `for i in $(seq 1 15); do ` +
        `curl -fsS http://127.0.0.1:8000/api/health && exit 0; sleep 2; done; ` +
        `echo '⚠️ 30 秒内 /api/health 未就绪，请 docker compose logs --tail=100 app 排查'; exit 0`,
    )
  } finally {
    conn.end()
  }

  log(`\x1b[32m部署完成\x1b[0m：${remoteImageRef}`)
  console.log('下一步：浏览器打开站点，确认能登录、任务列表正常。')
}

main().catch((error: unknown) => {
  console.error(
    `\n\x1b[31m部署失败\x1b[0m：${error instanceof Error ? error.message : String(error)}`,
  )
  process.exit(1)
})
