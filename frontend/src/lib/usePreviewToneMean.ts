import { useEffect, useState } from 'react'
import type { Adjustments } from './editor'
import type { Crop } from './crop'
import { toneLut } from './manual'

// Pillow contrast pivots around the image luminance mean, not CSS's fixed 50%.
export function usePreviewToneMean(src:string,values:Adjustments,crop:Crop|null|undefined,originalWidth?:number,originalHeight?:number){
  const [sample,setSample]=useState<{src:string;pixels:ImageData}|null>(null)
  const [result,setResult]=useState<{src:string;mean:number}|null>(null)
  useEffect(()=>{
    let cancelled=false
    const image=new Image()
    image.onload=()=>{
      if(cancelled)return
      try{
        // Contrast only needs the image's average luminance. Keep a small,
        // evenly resampled source so recalculating that mean never competes
        // with slider input on large photographs.
        const scale=Math.min(1,256/Math.max(image.naturalWidth,image.naturalHeight))
        const canvas=document.createElement('canvas')
        canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale))
        const context=canvas.getContext('2d',{willReadFrequently:true});if(!context)return
        context.drawImage(image,0,0,canvas.width,canvas.height)
        setSample({src,pixels:context.getImageData(0,0,canvas.width,canvas.height)})
      }catch{/* Keep the neutral pivot if sampling is unavailable. */}
    }
    image.src=src
    return()=>{cancelled=true}
  },[src])
  useEffect(()=>{
    if(!sample || sample.src!==src)return
    const pixels=sample.pixels,data=pixels.data
    const table=toneLut(values).map(n=>Math.floor(Math.min(255,n*values.brightness/100)))
    const x0=crop&&originalWidth ? Math.floor(crop.x/originalWidth*pixels.width):0
    const y0=crop&&originalHeight ? Math.floor(crop.y/originalHeight*pixels.height):0
    const x1=Math.min(pixels.width,crop&&originalWidth ? Math.max(x0+1,Math.ceil((crop.x+crop.width)/originalWidth*pixels.width)):pixels.width)
    const y1=Math.min(pixels.height,crop&&originalHeight ? Math.max(y0+1,Math.ceil((crop.y+crop.height)/originalHeight*pixels.height)):pixels.height)
    if(x0>=x1 || y0>=y1){setResult({src,mean:.5});return}
    let total=0,count=0,y=y0,frame=0
    const measure=()=>{
      const deadline=performance.now()+4
      do {
        for(let x=x0;x<x1;x++){
          const i=(y*pixels.width+x)*4
          total+=Math.round(.299*table[data[i]]+.587*table[data[i+1]]+.114*table[data[i+2]]);count++
        }
        y++
      } while(y<y1 && performance.now()<deadline)
      if(y<y1){frame=requestAnimationFrame(measure);return}
      setResult({src,mean:count ? Math.round(total/count)/255:.5})
    }
    // Keep the source-resolution calculation out of React's render path.
    frame=requestAnimationFrame(measure)
    return()=>cancelAnimationFrame(frame)
  },[sample,src,values.exposure,values.highlights,values.shadows,values.ambience,values.brightness,crop,originalWidth,originalHeight])
  return result?.src===src ? result.mean:.5
}
