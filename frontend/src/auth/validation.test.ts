import { describe, expect, it } from 'vitest'
import { validateEmail, validateName, validatePassword } from './validation'

describe('validation', () => {
  it.each(['a@b.co', ' murat.kaya@itu.edu.tr '])('accepts the e-mail address "%s"', (email) => {
    expect(validateEmail(email)).toBeUndefined()
  })

  it.each(['', 'murat', 'murat@itu', 'mu rat@itu.edu.tr'])('rejects the e-mail address "%s"', (email) => {
    expect(validateEmail(email)).toBeDefined()
  })

  it.each(['abcdefg1', 'şifreğüı1'])('accepts the password "%s"', (password) => {
    expect(validatePassword(password)).toBeUndefined()
  })

  it.each(['', 'abc1', 'abcdefgh', '12345678'])('rejects the password "%s"', (password) => {
    expect(validatePassword(password)).toBeDefined()
  })

  it('rejects a blank name', () => {
    expect(validateName('  ')).toBeDefined()
    expect(validateName('Can')).toBeUndefined()
  })
})
