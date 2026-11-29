import { useEffect, useRef, useState, type CSSProperties } from 'react'
import type { Adjustments } from '../lib/editor'
import { toneLut } from '../lib/manual'

// Tone source pixels before scaling: clipping after resampling changes the image.
// Reuse native buffers and yield between batches so slider input can interrupt work.
export function NativeTonePreview({src,values,style,fallbackFilter}:{src:string;values:Adjustments;style:CSSProperties;fallbackFilter:string}) {
  const canvas=useRef<HTMLCanvasElement>(null)
  const [viewport,setViewport]=useState({width:0,height:0})
  const [paintedSrc,setPaintedSrc]=useState<string|null>(null)
  const toneValues=useRef(values)
  const requestPaint=useRef<(()=>void)|null>(null)
  useEffect(()=>{
    toneValues.current=values
    requestPaint.current?.()
  },[values.exposure,values.highlights,values.shadows,values.ambience,values.brightness])
  useEffect(()=>{
    const element=canvas.current;if(!element)return
    const observer=new ResizeObserver(()=>setViewport({width:element.clientWidth,height:element.clientHeight}))
    observer.observe(element);return()=>observer.disconnect()
  },[])
  const [source,setSource]=useState<{src:string;image:ImageData;output:ImageData;buffer:HTMLCanvasElement;context:CanvasRenderingContext2D}|null>(null)
  useEffect(()=>{
    let cancelled=false
    const image=new Image()
    image.onload=()=>{
      if(cancelled)return
      try {
        const buffer=document.createElement('canvas');buffer.width=image.naturalWidth;buffer.height=image.naturalHeight
        const context=buffer.getContext('2d',{willReadFrequently:true});if(!context)return
        context.drawImage(image,0,0)
        setSource({src,image:context.getImageData(0,0,buffer.width,buffer.height),output:context.createImageData(buffer.width,buffer.height),buffer,context})
      } catch { /* The ordinary image remains available if canvas is unavailable. */ }
    }
    image.src=src
    return()=>{cancelled=true}
  },[src])
  useEffect(()=>{
    if(!source || source.src!==src || !canvas.current)return
    const element=canvas.current
    const context=element.getContext('2d');if(!context)return
    const input=source.image.data,output=source.output.data
    let offset=0,commitY=0,frame=0
    let activeValues=toneValues.current
    let table:number[]=[]
    const request=()=>{
      if(frame)return
      offset=0;commitY=0
      activeValues=toneValues.current
      table=toneLut(activeValues).map(value=>Math.max(0,Math.min(255,Math.floor(value*activeValues.brightness/100))))
      frame=requestAnimationFrame(paint)
    }
    const paint=()=>{
      // Safari can take several frames' worth of time to process a large
      // batch before this deadline is checked. Smaller batches keep input
      // commits responsive across engines.
      const deadline=performance.now()+1.5
      do {
        const end=Math.min(input.length,offset+4096)
        for(;offset<end;offset+=4){output[offset]=table[input[offset]];output[offset+1]=table[input[offset+1]];output[offset+2]=table[input[offset+2]];output[offset+3]=255}
      } while(offset<input.length && performance.now()<deadline)
      if(offset<input.length){frame=requestAnimationFrame(paint);return}
      // Upload the processed pixels in small bounded strips so WebKit/Chromium
      // main-thread compositing never blocks input commits.
      if(commitY<source.buffer.height){
        const rows=Math.max(1,Math.floor(16384/source.buffer.width))
        const height=Math.min(rows,source.buffer.height-commitY)
        source.context.putImageData(source.output,0,0,0,commitY,source.buffer.width,height)
        commitY+=height
        frame=requestAnimationFrame(paint)
        return
      }
      const width=Math.min(source.buffer.width,Math.max(1,Math.round(element.clientWidth*(window.devicePixelRatio||1))))
      const height=Math.min(source.buffer.height,Math.max(1,Math.round(element.clientHeight*(window.devicePixelRatio||1))))
      if(element.width!==width)element.width=width
      if(element.height!==height)element.height=height
      const scaled=width!==source.buffer.width || height!==source.buffer.height
      context.imageSmoothingEnabled=scaled
      if(scaled)context.imageSmoothingQuality=toneValues.current===activeValues ? 'medium' : 'low'
      context.drawImage(source.buffer,0,0,width,height)
      setPaintedSrc(current=>current===src ? current : src)
      frame=0
      // Finish each frame during a drag, then coalesce pending inputs to the latest.
      if(toneValues.current!==activeValues)request()
    }
    requestPaint.current=request
    request()
    return()=>{cancelAnimationFrame(frame);requestPaint.current=null}
  },[source,src,viewport.width,viewport.height])
  const ready=paintedSrc===src
  return <><img src={src} alt="" style={{...style,filter:fallbackFilter,visibility:ready?'hidden':'visible'}} decoding="sync"/><canvas ref={canvas} aria-hidden="true" style={{...style,display:'block',position:'absolute',left:style.left ?? 0,top:style.top ?? 0,visibility:ready?'visible':'hidden'}}/></>
}
