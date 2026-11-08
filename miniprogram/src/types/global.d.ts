declare namespace NodeJS {
  interface ProcessEnv {
    readonly NODE_ENV: 'development' | 'production' | 'test'
    readonly TARO_APP_API_BASE_URL?: string
  }
}
