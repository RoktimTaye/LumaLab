import { test, expect } from '@playwright/test'

test('native tone updates reuse buffers, yield to input and finish with the latest pixels', async ({ page }) => {
  await page.goto('/')
  const result = await page.evaluate(async () => {
    const reactPath = '/node_modules/.vite/deps/react.js'
    const domPath = '/node_modules/.vite/deps/react-dom_client.js'
    const reactDomPath = '/node_modules/.vite/deps/react-dom.js'
    const previewPath = '/src/components/NativeTonePreview.tsx'
    const editorPath = '/src/lib/editor.ts'
    const meanPath = '/src/lib/usePreviewToneMean.ts'
    const react = await import(reactPath)
    const dom = await import(domPath)
    const reactDom = await import(reactDomPath)
    const { createElement, useLayoutEffect } = react.default ?? react
    const { createRoot } = dom.default ?? dom
    const { flushSync } = reactDom.default ?? reactDom
    const { NativeTonePreview } = await import(previewPath)
    const { NEUTRAL } = await import(editorPath)
    const { usePreviewToneMean } = await import(meanPath)
    const fixture = document.createElement('canvas')
    fixture.width = 1600; fixture.height = 1200
    const context = fixture.getContext('2d')!
    context.fillStyle = 'rgb(64, 96, 128)'; context.fillRect(0, 0, 1600, 1200)
    const src = fixture.toDataURL()
    const host = document.createElement('div'); document.body.append(host)
    const root = createRoot(host)
    const inputDurations: number[] = []
    function Harness({ exposure, started }: { exposure: number; started: number }) {
      useLayoutEffect(() => { inputDurations.push(performance.now() - started) }, [started])
      const values = { ...NEUTRAL, exposure }
      const mean = usePreviewToneMean(src, values)
      return createElement('div', { 'data-tone-mean': mean }, createElement(NativeTonePreview, { src, values, style: { width: 1600, height: 1200 }, fallbackFilter: '' }))
    }
    const render = (exposure: number) => flushSync(() => root.render(createElement(Harness, { exposure, started: performance.now() })))
    render(0)
    for (let i = 0; ; i++) {
      if (host.querySelector('canvas')?.style.visibility === 'visible') break
      if (i === 300) throw new Error('Native tone canvas never painted')
      await new Promise(requestAnimationFrame)
    }
    await new Promise(resolve => setTimeout(resolve, 100))
    inputDurations.length = 0
    let allocations = 0
    const originalCreate = document.createElement.bind(document)
    document.createElement = ((...args: Parameters<typeof document.createElement>) => {
      if (args[0] === 'canvas') allocations++
      return originalCreate(...args)
    }) as typeof document.createElement
    const longTasks: number[] = []
    const observer = new PerformanceObserver(list => longTasks.push(...list.getEntries().map(entry => entry.duration)))
    if (PerformanceObserver.supportedEntryTypes.includes('longtask')) observer.observe({ type: 'longtask' })
    try {
      for (let i = 0; i < 40; i++) {
        await new Promise(requestAnimationFrame)
        render((i % 20) / 10)
      }
      render(1)
      const canvas = host.querySelector('canvas')!
      for (let i = 0; i < 300; i++) {
        await new Promise(requestAnimationFrame)
        const pixel = canvas.getContext('2d')!.getImageData(0, 0, 1, 1).data
        const mean = Number(host.querySelector('[data-tone-mean]')?.getAttribute('data-tone-mean'))
        if (pixel[0] === 128 && pixel[1] === 192 && pixel[2] === 255 && mean === 180 / 255) break
        if (i === 299) throw new Error(`Latest tone update was lost: ${[...pixel]}`)
      }
      await new Promise(resolve => setTimeout(resolve, 100))
      return { allocations, inputMaxMs: Math.max(...inputDurations), longTasks }
    } finally {
      document.createElement = originalCreate
      observer.disconnect(); root.unmount(); host.remove()
    }
  })
  console.log(`Native tone drag metrics: ${JSON.stringify(result)}`)
  expect(result.allocations).toBe(0)
  expect(result.inputMaxMs).toBeLessThan(16)
  expect(result.longTasks).toEqual([])
})
