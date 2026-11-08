import { defineConfig } from '@tarojs/cli'

export default defineConfig({
  projectName: 'info-aggregator-miniprogram',
  date: '2026-11-8',
  designWidth: 750,
  deviceRatio: {
    640: 2.34 / 2,
    750: 1,
    828: 1.81 / 2
  },
  sourceRoot: 'src',
  outputRoot: 'dist',
  plugins: [
    '@tarojs/plugin-framework-react',
    '@tarojs/plugin-platform-weapp'
  ],
  framework: 'react',
  compiler: {
    type: 'webpack5',
    prebundle: { enable: false }
  },
  defineConstants: {},
  copy: {
    patterns: [
      { from: 'src/assets/', to: 'dist/assets/' },
      { from: 'src/theme.json', to: 'dist/theme.json' }
    ],
    options: {}
  },
  mini: {
    postcss: {
      pxtransform: { enable: true, config: {} },
      url: { enable: true, config: { limit: 1024 } },
      cssModules: { enable: false }
    }
  },
  h5: {
    publicPath: '/',
    staticDirectory: 'static'
  }
})
