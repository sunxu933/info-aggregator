const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'

export const API_BASE_URL = (process.env.TARO_APP_API_BASE_URL || DEFAULT_API_BASE_URL).replace(/\/$/, '')

/** 微信云托管环境 ID; 设置后请求走 callContainer 内网通道 (免域名/免证书), API_BASE_URL 失效 */
export const CLOUD_ENV = process.env.TARO_APP_CLOUD_ENV || ''

export const REQUEST_TIMEOUT = 20000
export const PAGE_SIZE = 20
