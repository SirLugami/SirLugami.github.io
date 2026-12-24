/**
 * Loading, error and import flows. The canvas is replaced by a stub because
 * jsdom cannot draw; the rest of the app runs for real.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { exportDocument } from './test/fixtures'

vi.mock('./components/GraphCanvas', () => ({
  default: ({ visibility, selected }: { visibility: Uint8Array; selected: number | null }) => (
    <div data-testid="canvas">
      {visibility.reduce((sum, v) => sum + v, 0)} drawn, selected {String(selected)}
    </div>
  ),
}))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function publish(body: string, status = 200, type = 'application/json') {
  const fetch = vi.fn(async () => new Response(body, { status, headers: { 'content-type': type } }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function importFile(text: string, name = 'graph.json') {
  const file = new File([text], name, { type: 'application/json' })
  fireEvent.change(screen.getByTestId('file-input'), { target: { files: [file] } })
}

const demo = () => exportDocument({ metadata: { ...exportDocument().metadata, source: 'demo' } })
const status = () => screen.getByRole('status', { name: 'Data source' })

describe('App', () => {
  it('loads the published graph and shows statistics and the data source', async () => {
    const fetch = publish(JSON.stringify(demo()))
    render(<App />)
    expect(screen.getByText('Loading graph data…')).toBeTruthy()
    expect((await screen.findByTestId('canvas')).textContent).toBe('5 drawn, selected null')
    expect(fetch).toHaveBeenCalledWith('/data/graph.json', { cache: 'no-cache' })
    expect(status().textContent).toContain('Demo data')
    expect(screen.getByText('5 users · 4 connections')).toBeTruthy()
  })

  it('explains a missing graph and recovers with a local file', async () => {
    publish('<!doctype html>', 404, 'text/html')
    render(<App />)
    expect((await screen.findByRole('alert')).textContent).toContain('No published graph was found')
    importFile(JSON.stringify(exportDocument()), 'mine.json')
    await screen.findByTestId('canvas')
    expect(status().textContent).toContain('Local file')
    expect(status().textContent).toContain('mine.json · identified')
  })

  it('reports invalid published JSON', async () => {
    publish('{"nodes": [')
    render(<App />)
    expect((await screen.findByRole('alert')).textContent).toContain('not a valid JSON file')
  })

  it('keeps the current graph when an import is invalid, and can return to published data', async () => {
    publish(JSON.stringify(demo()))
    render(<App />)
    await screen.findByTestId('canvas')

    importFile('{"nodes": {}, "edges": []}', 'broken.json')
    expect((await screen.findByText('Could not open broken.json')).parentElement?.textContent).toContain(
      '"nodes" is missing or not an array',
    )
    expect(status().textContent).toContain('Demo data')

    const small = { metadata: {}, nodes: [{ id: '1', username: 'solo' }], edges: [] }
    importFile(JSON.stringify(small), 'small.json')
    expect(await screen.findByText('1 users · 0 connections')).toBeTruthy()
    expect(screen.queryByText('Could not open broken.json')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: /Published data/ }))
    expect(await screen.findByText('5 users · 4 connections')).toBeTruthy()
    expect(status().textContent).toContain('Demo data')
  })

  it('searches for a user and shows their details and connections', async () => {
    publish(JSON.stringify(exportDocument()))
    render(<App />)
    await screen.findByTestId('canvas')

    const search = screen.getByRole('combobox', { name: 'Search users' })
    fireEvent.focus(search)
    fireEvent.change(search, { target: { value: 'car' } })
    fireEvent.keyDown(search, { key: 'Enter' })

    const details = await screen.findByRole('complementary', { name: 'User details' })
    expect(within(details).getByRole('heading', { name: 'Carol' })).toBeTruthy()
    expect(within(details).getByText('1 step from seed')).toBeTruthy()
    expect(within(details).getByText('3 connections')).toBeTruthy()
    const mutual = within(details).getByRole('region', { name: 'Mutual friends with Alice' })
    expect(within(mutual).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringContaining('Bob'),
    ])
    const link = within(details).getByRole('link', { name: /Roblox profile/ })
    expect(link.getAttribute('href')).toBe('https://www.roblox.com/users/3/profile')
    expect(link.getAttribute('rel')).toContain('noopener')
    expect(screen.getByTestId('canvas').textContent).toBe('5 drawn, selected 2')

    // Path finding between two users.
    const target = within(details).getByRole('combobox', { name: 'Find path to user' })
    fireEvent.focus(target)
    fireEvent.change(target, { target: { value: 'erin' } })
    fireEvent.keyDown(target, { key: 'Enter' })
    expect(await screen.findByText(/No chain of friendships links Carol and Erin/)).toBeTruthy()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('complementary', { name: 'User details' })).toBeNull()
  })

  it('filters the graph and resets filters when a hidden user is picked', async () => {
    publish(JSON.stringify(exportDocument()))
    render(<App />)
    await screen.findByTestId('canvas')
    fireEvent.click(screen.getByRole('button', { name: '≤ 1' }))
    expect(screen.getByTestId('canvas').textContent).toContain('3 drawn')

    const search = screen.getByRole('combobox', { name: 'Search users' })
    fireEvent.focus(search)
    fireEvent.change(search, { target: { value: 'dave' } })
    fireEvent.click(screen.getByRole('option', { name: /Dave/ }))
    expect(screen.getByTestId('canvas').textContent).toBe('5 drawn, selected 3')
    expect(screen.getByText('Filters were reset to show this user.')).toBeTruthy()
  })

  it('shows a collector export with unavailable accounts and unknown links', async () => {
    publish(JSON.stringify(demo()))
    render(<App />)
    await screen.findByTestId('canvas')
    importFile(readFileSync(resolve(process.cwd(), 'src/test/collectorExport.fixture.json'), 'utf8'))
    expect(await screen.findByText(/Links between friends are unknown/)).toBeTruthy()
    expect(status().textContent).toContain('graph.json · identified')
    // The legend appears once the layout of the imported graph is ready.
    const legend = await screen.findByRole('list', { name: 'Node colors' })
    expect(within(legend).getByText('Friend list unavailable')).toBeTruthy()
    expect(within(legend).getByText('Temporary error')).toBeTruthy()
    expect(within(legend).getByText('Not expanded')).toBeTruthy()

    const search = screen.getByRole('combobox', { name: 'Search users' })
    fireEvent.focus(search)
    fireEvent.change(search, { target: { value: '5003' } })
    fireEvent.keyDown(search, { key: 'Enter' })
    const details = await screen.findByRole('complementary', { name: 'User details' })
    expect(within(details).getByRole('heading', { name: 'User 5003' })).toBeTruthy()
    expect(within(details).getAllByText('Friend list unavailable').length).toBeGreaterThan(0)
    expect(within(details).getByText('Data source')).toBeTruthy()
    // Shown both as the node's data source and on its connection's meta line.
    expect(within(details).getAllByText(/friends\/find/).length).toBeGreaterThanOrEqual(2)
    expect(within(details).getByText(/mutual unknown/)).toBeTruthy()
    const mutual = within(details).getByRole('region', { name: 'Mutual friends with Fake Owner' })
    expect(mutual.textContent).toContain('Unknown: the friend list of User 5003 was not collected.')
    expect(within(details).queryByRole('link', { name: /Roblox profile/ })).toBeNull()
  })

  it('merges several files picked at once, deduplicating users and connections', async () => {
    publish(JSON.stringify(demo()))
    render(<App />)
    await screen.findByTestId('canvas')

    const docA = {
      metadata: { source: 'collector', seed_id: '1' },
      nodes: [
        { id: '1', username: 'alice', displayName: 'Alice', depth: 0, status: 'expanded' },
        { id: '2', username: 'bob', displayName: 'Bob', depth: 1, status: 'not_expanded' },
      ],
      edges: [{ source: '1', target: '2' }],
    }
    const docB = {
      metadata: { source: 'collector', seed_id: '3' },
      nodes: [
        { id: '2', username: 'bob', displayName: 'Bob', depth: 2, status: 'expanded' },
        { id: '3', username: 'carol', displayName: 'Carol', depth: 1, status: 'permission_denied' },
      ],
      edges: [
        { source: '2', target: '1' },
        { source: '2', target: '3' },
      ],
    }
    const fileA = new File([JSON.stringify(docA)], 'a.json', { type: 'application/json' })
    const fileB = new File([JSON.stringify(docB)], 'b.json', { type: 'application/json' })
    fireEvent.change(screen.getByTestId('file-input'), { target: { files: [fileA, fileB] } })

    expect(await screen.findByText('3 users · 2 connections')).toBeTruthy()
    expect(status().textContent).toContain('a.json + b.json')
    expect(screen.getByText(/Merged from 2 datasets/)).toBeTruthy()
  })

  it('filters by expansion status and shows the counts', async () => {
    publish(JSON.stringify(demo()))
    render(<App />)
    await screen.findByTestId('canvas')
    importFile(readFileSync(resolve(process.cwd(), 'src/test/collectorExport.fixture.json'), 'utf8'))
    expect(await screen.findByText('5 users · 4 connections')).toBeTruthy()
    // Wait for the collector graph (the demo also shows 5 users): its coverage note proves the swap.
    expect(await screen.findByText(/Links between friends are unknown/)).toBeTruthy()

    fireEvent.click(screen.getByRole('checkbox', { name: /Temporary error/ }))
    expect(await screen.findByText('1 drawn, selected null')).toBeTruthy()
    fireEvent.click(screen.getByRole('checkbox', { name: /Temporary error/ }))
    expect(await screen.findByText('5 drawn, selected null')).toBeTruthy()
  })

  it('shows an empty state for a graph without users', async () => {
    publish(JSON.stringify({ metadata: {}, nodes: [], edges: [] }))
    render(<App />)
    expect(await screen.findByText('This graph has no users yet')).toBeTruthy()
  })
})
