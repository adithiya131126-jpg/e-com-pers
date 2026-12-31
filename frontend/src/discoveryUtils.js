export function toggleComparedProduct(current, product, limit = 3) {
  if (current.some((row) => row.id === product.id)) {
    return current.filter((row) => row.id !== product.id)
  }
  return current.length < limit ? [...current, product] : [...current.slice(1), product]
}
