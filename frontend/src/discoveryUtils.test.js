import test from 'node:test'
import assert from 'node:assert/strict'
import { toggleComparedProduct } from './discoveryUtils.js'

test('product comparison adds and removes distinct marketplace offers', () => {
  const first = { id: 'eBay:1', marketplace: 'eBay', price: 55, currency: 'USD' }
  const second = { id: 'Amazon:1', marketplace: 'Amazon', price: 50, currency: 'USD' }
  const selected = toggleComparedProduct([], first)
  assert.deepEqual(toggleComparedProduct(selected, second), [first, second])
  assert.deepEqual(toggleComparedProduct([first, second], first), [second])
})

test('comparison remains bounded to three products and replaces the oldest offer', () => {
  const selected = [{ id: '1' }, { id: '2' }, { id: '3' }]
  assert.deepEqual(toggleComparedProduct(selected, { id: '4' }), [{ id: '2' }, { id: '3' }, { id: '4' }])
})
