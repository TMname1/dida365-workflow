/// <reference types="vite/client" />

interface ImportMetaEnv {
  /**
   * 后端 API 绝对地址，仅生产构建需要（.env.production）。
   * 写完自动补齐结尾的 /api；留空则走相对路径 /api（本地 vite proxy）。
   * 详见 src/client/api/http.ts 的 resolveBase()。
   */
  readonly VITE_API_BASE?: string
}
