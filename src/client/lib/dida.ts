/** 滴答清单网页版域名；与后台 dida 客户端用的国内版域名保持一致。 */
const WEB_BASE = 'https://dida365.com'

/**
 * 网页版「定位到某个任务」的深链接。
 *
 * 形如 `https://dida365.com/webapp/#p/<清单ID>/tasks/<任务ID>`，
 * 用浏览器打开会直接跳到该任务所在的清单并选中它。
 */
export function taskUrl(projectId: string, taskId: string): string {
  return `${WEB_BASE}/webapp/#p/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}`
}
