import test from 'node:test'
import assert from 'node:assert/strict'
import { fallbackProductImage, nextProductImageIndex, productImageCandidates } from './productImages.js'

test('category image fallback selects a relevant local product illustration', () => {
  for (const [category, name, expected] of [
    ['Sneakers', 'Everyday Runner', 'sneakers.svg'],
    ['Hoodies', 'Pullover Hoodie', 'hoodies.svg'],
    ['T-shirts', 'Cotton Tee', 'tshirts.svg'],
    ['Caps', 'Everyday Cap', 'caps.svg'],
    ['Bags', 'Canvas Tote', 'bags.svg'],
  ]) {
    const url = fallbackProductImage({ id: 'p001', category, name })
    assert.match(url, /^\/images\/fallback\//)
    assert.ok(url.includes(expected))
  }
  assert.match(fallbackProductImage({ id: 'p002', category: 'Sneakers' }), /sneakers\.svg$/)
})

test('provider image URL stays first and the category photo is the error fallback', () => {
  const providerUrl = 'https://provider.example/item.jpg'
  const candidates = productImageCandidates({ id: 'external-1', category: 'Sneakers', image_url: providerUrl })
  assert.equal(candidates[0], providerUrl)
  assert.match(candidates[1], /images\/fallback\/sneakers\.svg/)
})

test('missing product image starts with its category photo', () => {
  assert.deepEqual(productImageCandidates({ id: 'p001', category: 'Bags' }), [fallbackProductImage({ id: 'p001', category: 'Bags' })])
})

test('failed provider image advances to category fallback then stops retrying', () => {
  assert.equal(nextProductImageIndex(0, 2), 1)
  assert.equal(nextProductImageIndex(1, 2), -1)
  assert.equal(nextProductImageIndex(0, 1), -1)
})
