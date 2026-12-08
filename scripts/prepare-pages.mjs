#!/usr/bin/env node
/**
 * `pnpm deploy:client` 在上传前跑这一遍：
 *
 * 1. 确认 .env.production 存在且 VITE_API_BASE 是绝对地址；
 * 2. 确认构建产物里真的带上了那个域名；
 * 3. 复制 dist/index.html → dist/404.html 做 SPA 深链兜底。
 *
 * 第 1、2 步是防"静默部署一个坏前端"：产物里若是相对路径 /api，
 * 部署到 Pages 上会请求 todo.<域名>/api（Pages 没有这个路由）→ 登录页能开、但什么都点不动。
 *
 * 为什么兜底用 404.html 而不是 _redirects 写 `/* /index.html 200`：
 * CF Pages 有一条关不掉的"去 .html 扩展名"规范化，通配规则会变成无限 308（另一个项目踩过）。
 */
import { copyFileSync, existsSync, readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'

const root = process.cwd()
const dist = path.join(root, 'dist')
const index = path.join(dist, 'index.html')
const fallback = path.join(dist, '404.html')
const envFile = path.join(root, '.env.production')

function fail(message) {
  console.error(`[prepare-pages] ❌ ${message}`)
  process.exit(1)
}

if (!existsSync(index)) {
  fail(`找不到 ${index}，请先跑 pnpm build-only`)
}

if (!existsSync(envFile)) {
  fail('缺少 .env.production。首次请执行：cp .env.production.example .env.production')
}

const apiBase = readFileSync(envFile, 'utf8')
  .split(/\r?\n/)
  .map((line) => line.match(/^\s*VITE_API_BASE\s*=\s*(.+?)\s*$/))
  .find(Boolean)?.[1]

if (!apiBase) {
  fail('.env.production 里没有 VITE_API_BASE')
}

let host
try {
  host = new URL(apiBase).host
} catch {
  fail(`VITE_API_BASE 必须是绝对地址（当前值：${apiBase}）`)
}

const assetsDir = path.join(dist, 'assets')
const jsFiles = existsSync(assetsDir)
  ? readdirSync(assetsDir)
      .filter((name) => name.endsWith('.js'))
      .map((name) => path.join(assetsDir, name))
  : []

const injected = jsFiles.some((file) => readFileSync(file, 'utf8').includes(host))

if (!injected) {
  fail(`产物里找不到 ${host}，说明这次构建没读到 .env.production。请重新 pnpm build-only`)
}

copyFileSync(index, fallback)
console.log(`[prepare-pages] ✅ dist/404.html 已生成；API 基地址 = ${apiBase}`)
