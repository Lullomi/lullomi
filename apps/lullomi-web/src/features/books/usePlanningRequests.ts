import { onBeforeUnmount, ref } from 'vue'
import { api } from '../../shared/http'
import { useLockedDraft } from '../../shared/session'

// 仅用于建书和策划提交。作者及页面由 useLockedDraft 隔离，路径区分作品、分支和操作。
// 请求是否已确认与表单是否有输入无关，例如点选回答时输入框可以为空。
export function usePlanningRequests(name: string) {
  const controller = new AbortController()
  const { signal } = controller
  onBeforeUnmount(() => controller.abort())
  const attempts = ref<{ signature: string; key: string }[]>([])
  const restore = useLockedDraft(name + ':requests', () => !!attempts.value.length, { attempts })
  restore()

  return async function post<T>(path: string, body: unknown) {
    signal.throwIfAborted()
    const signature = JSON.stringify([path, body])
    let attempt = attempts.value.find((item) => item.signature === signature)
    if (!attempt) {
      attempt = { signature, key: crypto.randomUUID() }
      attempts.value.push(attempt)
    }
    const result = await api<T>(path, 'POST', body, undefined, attempt.key, signal)
    signal.throwIfAborted()
    attempts.value = attempts.value.filter((item) => item.signature !== signature)
    return result
  }
}
