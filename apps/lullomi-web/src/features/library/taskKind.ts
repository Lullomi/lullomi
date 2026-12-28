const names: Record<string, string> = {
  write: '单章写作',
  inline: '续写',
  analyze_history: '旧稿分析',
  analysis: '旧稿分析',
  book_discussion: '新书策划对话',
  planning: '策划提案',
  extract: '提取记忆',
  study: '拆书',
  question: '问这本书',
  resource_organize: '整理资料',
  debug: '节点调试',
}

export function taskKind(kind: string | null, chapter: string | null) {
  if (kind === 'review') return chapter !== null ? '单章审稿' : '批量审稿'
  return (kind && names[kind]) || '后台任务'
}
