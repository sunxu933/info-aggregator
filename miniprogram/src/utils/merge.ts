export function mergeUniqueById<T>(current: T[], incoming: T[], getId: (item: T) => number): T[] {
  const seen = new Set<number>()
  return [...current, ...incoming].filter((item) => {
    const id = getId(item)
    if (seen.has(id)) return false
    seen.add(id)
    return true
  })
}
