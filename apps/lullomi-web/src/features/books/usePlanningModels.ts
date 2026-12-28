import { computed, onMounted, ref } from 'vue'
import { api, useAction, type S } from '../../shared/http'
import { session } from '../../shared/session'

type Target = { profile: S['ModelProfileInfo']; connection: S['ConnectionInfo'] }

function identity({ profile, connection }: Target) {
  return {
    model: profile.id,
    connection: connection.id,
    endpointVersion: connection.endpoint_version,
    profileVersion: profile.lock_version,
  }
}

export function usePlanningModels() {
  const { run, busy: loading, error } = useAction()
  const user = session()
  const owner = user.me!.id
  const loaded = ref(false)
  const links = ref<S['ConnectionInfo'][]>([])
  const accountAllowed = ref(true)
  const connections = computed(() =>
    links.value.flatMap((connection) =>
      connection.profiles.map((profile) => ({ profile, connection })),
    ),
  )
  const authorized = (c: S['ConnectionInfo']) => c.authorized_version === c.endpoint_version
  // 只有未选择过模型的新页面可以用默认值。null 表示必须由作者重新选择。
  const choice = ref<ReturnType<typeof identity> | null>()
  const preferred = ref('')
  const target = computed(() => {
    const saved = choice.value
    const rows = connections.value
    if (saved === undefined)
      return (
        rows.find((t) => t.profile.id === preferred.value) ??
        rows.find((t) => authorized(t.connection)) ??
        rows[0]
      )
    if (!saved) return
    return rows.find(
      ({ profile, connection }) =>
        profile.id === saved.model &&
        connection.id === saved.connection &&
        profile.lock_version === saved.profileVersion &&
        connection.endpoint_version === saved.endpointVersion &&
        authorized(connection),
    )
  })
  const model = computed({
    get: () => target.value?.profile.id ?? '',
    set: (id: string) => {
      const row = connections.value.find((t) => t.profile.id === id)
      choice.value = row ? identity(row) : null
    },
  })
  // 模型目录和对话详情可能按任一顺序返回。只要发现配置失效，就保持未选中。
  function validateSelection() {
    if (loaded.value && choice.value !== undefined && (!target.value || !accountAllowed.value))
      choice.value = null
  }
  const selection = computed({
    get: () => {
      if (!loaded.value) return choice.value ?? null
      return target.value && authorized(target.value.connection) ? identity(target.value) : null
    },
    set: (saved) => {
      choice.value = saved
      validateSelection()
    },
  })
  function preferModel(id: string) {
    preferred.value = id
    choice.value = undefined
  }
  const issue = computed(() => {
    if (loading.value) return '正在读取模型…'
    if (error.value) return error.value
    if (!accountAllowed.value) return '账号已关闭外发，请在个人空间开启后刷新模型。'
    if (!target.value && choice.value !== undefined)
      return '原模型或授权已变化，请重新选择策划模型。'
    if (!target.value) return '请先配置策划模型，再回到这里刷新。'
    if (!authorized(target.value.connection)) return '模型地址尚未授权，请核对地址并重新授权。'
    return ''
  })
  function reload() {
    return run(async () => {
      const [data, author] = await Promise.all([
        api<S['ConnectionInfoPage']>('/connections'),
        api<S['AuthorProfile']>('/me'),
      ])
      if (user.me?.id !== owner || user.locked) return
      if (author.id !== owner) {
        window.dispatchEvent(new Event('expired'))
        return
      }
      links.value = data.items
      accountAllowed.value = author.preferences.external_allowed !== false
      loaded.value = true
      validateSelection()
    })
  }
  onMounted(reload)
  return {
    model,
    selection,
    preferModel,
    connections,
    target,
    issue,
    loading,
    reload,
    accountAllowed,
  }
}
