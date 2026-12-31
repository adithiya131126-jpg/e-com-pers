import { useState } from 'react'
import { nextProductImageIndex, productImageCandidates } from './productImages.js'

export default function ProductImage({ product, alt, className = '', loading = 'lazy' }) {
  const candidates = productImageCandidates(product)
  const [candidateIndex, setCandidateIndex] = useState(0)
  const [unavailable, setUnavailable] = useState(false)
  const category = product?.category || 'Product'

  if (unavailable || !candidates.length) {
    return <div className={`${className} product-image-fallback`} role="img" aria-label={`${category} image unavailable`}><span>{category}</span></div>
  }

  return <img
    className={className}
    src={candidates[candidateIndex]}
    alt={alt ?? product?.name ?? category}
    loading={loading}
    decoding="async"
    onError={() => {
      const nextIndex = nextProductImageIndex(candidateIndex, candidates.length)
      if (nextIndex === -1) setUnavailable(true)
      else setCandidateIndex(nextIndex)
    }}
  />
}
