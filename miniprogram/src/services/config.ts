const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'

export const API_BASE_URL = (process.env.TARO_APP_API_BASE_URL || DEFAULT_API_BASE_URL).replace(/\/$/, '')
export const REQUEST_TIMEOUT = 20000
export const PAGE_SIZE = 20
