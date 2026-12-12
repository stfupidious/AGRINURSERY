const assert = require('node:assert/strict')
const fs = require('node:fs')
const Module = require('node:module')
const path = require('node:path')
const test = require('node:test')
const ts = require('typescript')

const sourcePath = path.join(__dirname, '..', 'src', 'environment.ts')
const compiled = ts.transpile(fs.readFileSync(sourcePath, 'utf8'), {
  module: ts.ModuleKind.CommonJS,
  target: ts.ScriptTarget.ES2022,
})
const environmentModule = new Module(sourcePath, module)
environmentModule.filename = sourcePath
environmentModule.paths = Module._nodeModulePaths(path.dirname(sourcePath))
environmentModule._compile(compiled, sourcePath)
const { soilCondition, soilStateLabel } = environmentModule.exports

test('dashboard soil condition uses the backend category and label', () => {
  assert.equal(soilCondition(85.393, 'moderate', true).label, 'MODERATELY MOIST')
  assert.equal(soilCondition(20, 'dry', true).label, 'DRY')
  assert.equal(soilCondition(90.07, 'wet', true).label, 'WET')
})

test('history labels share the backend classification names', () => {
  assert.equal(soilStateLabel('moderately_moist'), 'MODERATELY MOIST')
  assert.equal(soilStateLabel('normal'), 'MODERATELY MOIST')
  assert.equal(soilStateLabel('unknown'), 'UNKNOWN')
})

test('unavailable readings do not show a soil condition', () => {
  assert.equal(soilCondition(null, 'moderate', false).label, 'Unavailable')
  assert.equal(soilCondition(null, 'unknown', true).label, 'UNKNOWN')
})
