export const PASSWORD_RULE = 'At least 8 characters, with a letter and a number.'

export function validateName(name: string) {
  return name.trim() ? undefined : 'Enter your name.'
}

export function validateEmail(email: string) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) ? undefined : 'Enter a valid e-mail address.'
}

export function validatePassword(password: string) {
  const valid = password.length >= 8 && /\p{L}/u.test(password) && /\d/.test(password)
  return valid ? undefined : 'The password does not meet the rule below.'
}
