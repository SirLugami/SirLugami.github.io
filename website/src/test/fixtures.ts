/** A tiny graph in the collector's export format, shared by tests. */
export function exportDocument(overrides: Record<string, unknown> = {}) {
  const user = (id: string, username: string, depth: number) => ({
    id,
    username,
    displayName: username[0].toUpperCase() + username.slice(1),
    profileUrl: `https://www.roblox.com/users/${id}/profile`,
    depth,
  })
  // 1 - 2 - 3 - 4   and 5 on its own; 1 - 3 closes a triangle.
  return {
    metadata: {
      generated_at: '2026-12-01T12:00:00Z',
      total_users: 5,
      total_connections: 4,
      crawl_depth: 3,
      source: 'collector',
      seed_id: '1',
    },
    nodes: [user('1', 'alice', 0), user('2', 'bob', 1), user('3', 'carol', 1), user('4', 'dave', 2), user('5', 'erin', 3)],
    edges: [
      { source: '1', target: '2' },
      { source: '1', target: '3' },
      { source: '2', target: '3' },
      { source: '3', target: '4' },
    ],
    ...overrides,
  }
}
