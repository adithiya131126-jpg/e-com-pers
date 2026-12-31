const categoryImages = {
  sneakers: ['/images/fallback/sneakers.svg'],
  hoodies: ['/images/fallback/hoodies.svg'],
  tshirts: ['/images/fallback/tshirts.svg'],
  caps: ['/images/fallback/caps.svg'],
  bags: ['/images/fallback/bags.svg'],
}

function categoryKey(product = {}) {
  const value = `${product.category || ''} ${product.name || ''}`.toLowerCase()
  if (/sneaker|shoe|trainer|runner/.test(value)) return 'sneakers'
  if (/hood|sweatshirt|fleece|sweater/.test(value)) return 'hoodies'
  if (/t.?shirt|tee|shirt/.test(value)) return 'tshirts'
  if (/cap|hat|headwear/.test(value)) return 'caps'
  if (/bag|backpack|tote|duffel/.test(value)) return 'bags'
  return 'bags'
}

export function fallbackProductImage(product = {}) {
  const images = categoryImages[categoryKey(product)]
  const index = Number.parseInt(String(product.id || '').replace(/\D/g, '').slice(-2), 10) || 0
  return images[index % images.length]
}

export function productImageCandidates(product = {}) {
  const primary = product.image_url || product.image || ''
  const fallback = fallbackProductImage(product)
  return primary === fallback ? [fallback] : [primary, fallback].filter(Boolean)
}

export function nextProductImageIndex(currentIndex, candidateCount) {
  return currentIndex + 1 < candidateCount ? currentIndex + 1 : -1
}
