import {defineStore} from 'pinia'
import {ref,shallowRef,watch,onBeforeUnmount,toValue,type Ref} from 'vue'
import {useRoute} from 'vue-router'
import {api,credentials,Problem,type Chapter,type S,type Draft} from './http'
import Dexie, {type Table} from 'dexie'
export type Copy={key:string,owner:string,path:string,etag:string,paragraphs:{id:string,text:string}[],time:number,request:string,newChapter?:{id:string,title:string,volume:string|null}}
export type PaperCache={key:string,owner:string,book:string,title:string,base:string,orderVersion?:number,chapters:Chapter[],volumes:S['VolumeInfo'][],drafts:Draft[],outlines:S['OutlineNodeInfo'][],people:S['EntityInfo'][],worlds:S['WorldInfo'][]}
const db=new Dexie('lullomi-writing') as Dexie & {copies:Table<Copy,string>,papers:Table<PaperCache,string>}
db.version(1).stores({copies:'key,owner,path'})
db.version(2).stores({papers:'key,owner,book'})
export const copies=db.copies,papers=db.papers
// 同一编辑器串行推进已落盘的版本。标签之间的比较与写入必须共用一次事务。
export function copyWriter(base?: Copy) {
  let saved = base
  let pending = Promise.resolve()
  function enqueue<T>(action: () => Promise<T>) {
    const result = pending.then(action)
    pending = result.then(() => {}, () => {})
    return result
  }
  return {
    write(next: Copy) {
      return enqueue(() => db.transaction('rw', copies, async () => {
        const key = saved?.key ?? next.key
        const current = await copies.get(key)
        const fork = current && (current.owner !== next.owner || current.path !== next.path ||
          current.request !== saved?.request)
        const row = {...next, key: fork ? crypto.randomUUID() : key}
        if (!current || fork) await copies.add(row)
        else await copies.put(row)
        return row
      }).then(row => {
        saved = row
        return row
      }))
    },
    acknowledge(copy: Copy) {
      return enqueue(async () => {
        if (!saved || saved.request !== copy.request) return
        await discardCopy(saved)
        saved = undefined
      })
    },
  }
}

export function matchingCopy(row: Copy) {
  return copies.where('key').equals(row.key).filter(c =>
    c.owner === row.owner && c.path === row.path && c.request === row.request)
}
export function discardCopy(row: Copy) {
  return matchingCopy(row).delete()
}

const pendingPrefix = 'lullomi.pending.'
const pendingTabs = new Map<string, number>()
const pendingHere = ref(new Set<string>())
const channel = new BroadcastChannel('lullomi-session')
const pendingLifetime = 150_000
export function protectDraft(owner: string, isPending: () => boolean) {
  const key = pendingPrefix + owner + '.' + crypto.randomUUID()
  let release: (() => void) | undefined
  let pulse: number | undefined
  function announce(at: number) {
    try {
      if (at) localStorage.setItem(key, String(at))
      else localStorage.removeItem(key)
    } catch { /* 已打开的标签仍通过频道收到状态。 */ }
    channel.postMessage({ type: 'draft', key, at })
  }
  function startPulse() {
    announce(Date.now())
    pulse = window.setInterval(() => announce(Date.now()), 30_000)
  }
  function stop() {
    if (!pendingHere.value.delete(key)) return
    release?.()
    release = undefined
    if (pulse !== undefined) { clearInterval(pulse); pulse = undefined }
    announce(0)
  }
  function update() {
    if (!isPending()) return stop()
    if (pendingHere.value.has(key)) return
    pendingHere.value.add(key)
    startPulse()
    if (!navigator.locks) return
    const held = new Promise<void>(resolve => { release = resolve })
    void navigator.locks.request(key, () => held).catch(() => {})
  }
  watch(isPending, update, { immediate: true, flush: 'sync' })
  function pagehide(){if(!isPending())stop()}
  window.addEventListener('pagehide', pagehide)
  window.addEventListener('pageshow', update)
  onBeforeUnmount(() => {
    stop()
    window.removeEventListener('pagehide', pagehide)
    window.removeEventListener('pageshow', update)
  })
  return stop
}
function hasPending(owner: string) {
  const prefix = pendingPrefix + owner + '.'
  if (pendingHere.value.size) return true
  const now = Date.now()
  let found = false
  try {
    for (let index = localStorage.length - 1; index >= 0; index--) {
      const key = localStorage.key(index)
      if (!key?.startsWith(prefix)) continue
      const timestamp = Number(localStorage.getItem(key))
      if (now - timestamp > pendingLifetime) localStorage.removeItem(key)
      else found = true
    }
  } catch { return true }
  for (const [key, timestamp] of pendingTabs) {
    if (!key.startsWith(prefix)) continue
    if (now - timestamp > pendingLifetime) pendingTabs.delete(key)
    else found = true
  }
  return found
}
export function offlineOwner(){
 if(localStorage.getItem('shared')==='1')return
 const owner=sessionStorage.getItem('offline.owner')
 if(owner&&owner===localStorage.getItem('offline.owner')&&Number(sessionStorage.getItem('offline.until'))>Date.now())return owner
}
export function stopOffline(){sessionStorage.removeItem('offline.owner');sessionStorage.removeItem('offline.until');localStorage.removeItem('offline.owner')}
export function allowOffline(owner:string){sessionStorage.setItem('offline.owner',owner);sessionStorage.setItem('offline.until',String(Date.now()+12*60*60*1000));localStorage.setItem('offline.owner',owner)}

// 仅在当前标签的内存中保存明确选择的表单字段和未确认的操作标识。不要传入凭据、会话或运行中的请求。
const lockedDrafts = new Map<string, Map<string, string>>()
export function useLockedDraft(
  name: string | (() => string),
  dirty: () => boolean,
  fields: Record<string, Ref<unknown>>,
) {
  const user = session(), route = useRoute(), owner = user.me!.id
  const key = () => JSON.stringify([route.fullPath, toValue(name)])
  let active = true
  onBeforeUnmount(() => {
    active = false
    if (!user.locked || user.me || !dirty()) return
    const drafts = lockedDrafts.get(owner) ?? new Map<string, string>()
    const values = Object.entries(fields).map(([field, input]) => [field, input.value])
    drafts.set(key(), JSON.stringify(Object.fromEntries(values)))
    lockedDrafts.set(owner, drafts)
  })
  // 异步表单须先完成初始化，避免服务器初值覆盖本次恢复的输入。
  return function restore() {
    if (!active || user.me?.id !== owner) return false
    const id = key(), drafts = lockedDrafts.get(owner), snapshot = drafts?.get(id)
    if (!drafts || !snapshot) return false
    const values = JSON.parse(snapshot)
    for (const [field, input] of Object.entries(fields)) input.value = values[field]
    drafts.delete(id)
    if (!drafts.size) lockedDrafts.delete(owner)
    return true
  }
}

export const session=defineStore('session',()=>{
const offline=shallowRef<PaperCache>();const me=shallowRef<S['AuthorProfile']>();const ready=ref(false),locked=ref(false),shared=ref(localStorage.getItem('shared')==='1'),lockWarning=ref('')
let deferredLock = false
let generation = 0
function lock() {
  generation++
  credentials()
  if (me.value || offline.value) locked.value = true
  // 其他标签的草稿只阻止主动退出，不能让本页继续沿用已经失效的身份。
  if (pendingHere.value.size) {
    deferredLock = true
    lockWarning.value = '本页有尚未同步的正文，请先同步或下载正文。'
    return false
  }
  deferredLock = false
  me.value = undefined
  offline.value = undefined
  ready.value = true
  sessionStorage.removeItem('offline.owner')
  lockWarning.value = ''
  return true
}
function expire() {
  if (lock()) stopOffline()
}
watch(() => pendingHere.value.size, count => {
  if (!count && deferredLock) expire()
})
function lockOffline(){if(offline.value)lock()}
channel.onmessage = event => {
  const data = event.data as {type?:string,key?:string,at?:number}
  if (data.type === 'draft' && data.key?.startsWith(pendingPrefix)) {
    if (data.at) pendingTabs.set(data.key, data.at)
    else pendingTabs.delete(data.key)
    return
  }
  if (data.type === 'login' || data.type === 'logout') expire()
}
window.addEventListener('expired', expire)
async function init(expectedOwner?: string) {
  const current = ++generation
  try {
    const profile = await api<S['AuthorProfile']>('/me')
    if (current !== generation) return
    if (expectedOwner && expectedOwner !== profile.id) {
      throw new Problem(409, 'session_changed', '账号已切换，请重新登录。')
    }
    me.value = profile
    offline.value = undefined
    locked.value = false
    if (offlineOwner() && offlineOwner() !== profile.id) stopOffline()
  } catch (e) {
    if (current !== generation) return
    if (e instanceof Problem && e.code === 'session_changed') {
      expire()
      throw e
    }
    if (e instanceof Problem && e.status === 401) return expire()
    const owner = offlineOwner(), book = location.pathname.match(/^\/book\/([a-f0-9-]+)\/write(?:\/|$)/)?.[1]
    if (e instanceof TypeError && owner && book) {
      const row = await papers.get(owner + ':' + book)
      if (current === generation && row && row.owner === owner && offlineOwner() === owner) {
        offline.value = row
        return
      }
    }
    throw e
  } finally {
    ready.value = true
  }
}
async function login(form: S['Login']) {
  const auth = await api<S['LoginResult']>('/auth/login', 'POST', form)
  stopOffline()
  credentials(auth.csrf_token)
  shared.value = !!form.shared
  localStorage.setItem('shared', shared.value ? '1' : '0')
  channel.postMessage({type:'login'})
  await init(auth.id)
}
function endSession(id:string){
 if(!lock()){channel.postMessage({type:'logout',owner:id});return false}
 lockedDrafts.delete(id)
 stopOffline();if(!shared.value)void papers.where('owner').equals(id).delete();localStorage.removeItem('reading:'+id);sessionStorage.removeItem('reading:'+id);locked.value=false;channel.postMessage({type:'logout',owner:id});return true
}
async function logout(){if(!me.value)return;const id=me.value.id;if(hasPending(id))throw Error('另一个标签页有尚未同步的正文。请先回到该标签页完成同步，再退出登录。');if(!shared.value&&await copies.where('owner').equals(id).count())throw Error('仍有未同步稿件，请先在书架核对本机副本。');await api('/auth/logout','POST');if(!endSession(id))throw Error('另一个标签页开始编辑了正文，退出登录已暂停。请先同步或下载该正文。')}
return{me,offline,lockOffline,ready,locked,shared,lockWarning,login,init,logout,endSession}
})
export function reading(id?:string,chapterId?:string){const user=session();const storage=user.shared?sessionStorage:localStorage;const key='reading:'+user.me!.id;const map=JSON.parse(storage.getItem(key)||'{}') as Record<string,string>;if(id&&chapterId)storage.setItem(key,JSON.stringify({[id]:chapterId,...Object.fromEntries(Object.entries(map).filter(([k])=>k!==id))}));return map}
