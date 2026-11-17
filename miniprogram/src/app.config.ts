export default defineAppConfig({
  pages: [
    'pages/home/index',
    'pages/discover/index',
    'pages/top20/index',
    'pages/policy/index',
    'pages/profile/index',
    'pages/article/index',
    'pages/login/index',
    'pages/favorites/index',
    'pages/domain-manage/index',
    'pages/webview/index'
  ],
  window: {
    backgroundTextStyle: 'dark',
    navigationBarBackgroundColor: '#F6F8FC',
    navigationBarTitleText: '秒知零一',
    navigationBarTextStyle: 'black',
    backgroundColor: '#F6F8FC',
    enablePullDownRefresh: false
  },
  tabBar: {
    color: '#64748B',
    selectedColor: '#2563EB',
    backgroundColor: '#FFFFFF',
    borderStyle: 'white',
    list: [
      { pagePath: 'pages/home/index', text: '精选', iconPath: 'assets/tabbar/home.png', selectedIconPath: 'assets/tabbar/home-active.png' },
      { pagePath: 'pages/discover/index', text: '发现', iconPath: 'assets/tabbar/discover.png', selectedIconPath: 'assets/tabbar/discover-active.png' },
      { pagePath: 'pages/top20/index', text: '榜单', iconPath: 'assets/tabbar/top20.png', selectedIconPath: 'assets/tabbar/top20-active.png' },
      { pagePath: 'pages/policy/index', text: '政策', iconPath: 'assets/tabbar/policy.png', selectedIconPath: 'assets/tabbar/policy-active.png' },
      { pagePath: 'pages/profile/index', text: '我的', iconPath: 'assets/tabbar/profile.png', selectedIconPath: 'assets/tabbar/profile-active.png' }
    ]
  },
  darkmode: true,
  themeLocation: 'theme.json',
  lazyCodeLoading: 'requiredComponents',
  networkTimeout: {
    request: 20000
  }
})
