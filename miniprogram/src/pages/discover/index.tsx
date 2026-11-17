import { useRef, useState } from 'react'
import { Button, Input, Picker, Text, View } from '@tarojs/components'
import Taro, { useDidShow, useReachBottom } from '@tarojs/taro'
import ArticleCard from '../../components/ArticleCard'
import DomainScroller from '../../components/DomainScroller'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import type { Article, Domain, InterestRecommendations, PolicyFacets } from '../../types/api'
import { getArticleId } from '../../utils/article'
import { mergeUniqueById } from '../../utils/merge'
import { selectDomainForHome } from '../../utils/navigation'
import './index.css'

type Mode = 'search' | 'policy' | 'interests'

interface PolicyFilters {
  region: string
  docType: string
  authority: string
  days?: number
  query: string
}

const INITIAL_FILTERS: PolicyFilters = { region: '', docType: '', authority: '', query: '' }
const TIME_OPTIONS = [
  { label: '全部时间', days: undefined },
  { label: '最近 7 天', days: 7 },
  { label: '最近 30 天', days: 30 },
  { label: '最近 90 天', days: 90 },
  { label: '最近一年', days: 365 }
]

export default function DiscoverPage() {
  const [mode, setMode] = useState<Mode>('search')
  const [domains, setDomains] = useState<Domain[]>([])
  const [domainId, setDomainId] = useState<number | null>(null)
  const [searchInput, setSearchInput] = useState('')
  const [query, setQuery] = useState('')
  const [searchItems, setSearchItems] = useState<Article[]>([])
  const [searchTotal, setSearchTotal] = useState(0)
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [facets, setFacets] = useState<PolicyFacets | null>(null)
  const [filters, setFilters] = useState<PolicyFilters>(INITIAL_FILTERS)
  const [policyKeyword, setPolicyKeyword] = useState('')
  const [policyItems, setPolicyItems] = useState<Article[]>([])
  const [policyTotal, setPolicyTotal] = useState(0)
  const [policyLoading, setPolicyLoading] = useState(false)
  const [policyError, setPolicyError] = useState<string | null>(null)
  const [recommendations, setRecommendations] = useState<InterestRecommendations | null>(null)
  const [recommendationLoading, setRecommendationLoading] = useState(false)
  const [recommendationError, setRecommendationError] = useState<string | null>(null)
  const [accepting, setAccepting] = useState<string | null>(null)
  const [accepted, setAccepted] = useState<string[]>([])
  const [customName, setCustomName] = useState('')
  const [customDesc, setCustomDesc] = useState('')
  const [creatingCustom, setCreatingCustom] = useState(false)
  const [createMessage, setCreateMessage] = useState<string | null>(null)
  const [initialLoading, setInitialLoading] = useState(true)
  const initialized = useRef(false)
  const searchRequest = useRef(0)
  const policyRequest = useRef(0)

  async function bootstrap() {
    try {
      await ensureSession()
      const response = await api.domains.list()
      setDomains(response.items)
    } catch (cause) {
      if (!Taro.getStorageSync('info-aggregator.access-token')) redirectToLogin()
      else setSearchError(errorMessage(cause))
    } finally {
      setInitialLoading(false)
    }
  }

  useDidShow(() => {
    if (!initialized.current) {
      initialized.current = true
      void bootstrap()
    }
  })

  async function runSearch(reset: boolean, searchQuery = query, domain = domainId, current = searchItems) {
    const normalized = searchQuery.trim()
    if (normalized.length < 2) {
      setSearchError('请输入至少 2 个字符再搜索')
      return
    }
    const sequence = ++searchRequest.current
    setSearchLoading(true)
    setSearchError(null)
    try {
      const response = await api.content.search(normalized, domain, reset ? 0 : current.length)
      if (sequence !== searchRequest.current) return
      setSearchItems(reset ? response.items : mergeUniqueById(current, response.items, getArticleId))
      setSearchTotal(response.total)
      if (reset) void api.interests.trackSearch(normalized).catch(() => undefined)
    } catch (cause) {
      if (sequence === searchRequest.current) setSearchError(errorMessage(cause))
    } finally {
      if (sequence === searchRequest.current) setSearchLoading(false)
    }
  }

  function submitSearch() {
    if (searchLoading) return
    const normalized = searchInput.trim()
    if (normalized.length < 2) {
      setSearchError('请输入至少 2 个字符再搜索')
      return
    }
    setQuery(normalized)
    setSearchItems([])
    void runSearch(true, normalized, domainId, [])
  }

  function clearSearch() {
    searchRequest.current += 1
    setSearchInput('')
    setQuery('')
    setSearchItems([])
    setSearchTotal(0)
    setSearchError(null)
    setSearchLoading(false)
  }

  function changeDomain(next: number | null) {
    setDomainId(next)
    if (query) {
      setSearchItems([])
      void runSearch(true, query, next, [])
    }
  }

  async function loadPolicies(reset: boolean, nextFilters = filters, current = policyItems) {
    const sequence = ++policyRequest.current
    setPolicyLoading(true)
    setPolicyError(null)
    try {
      const [response, facetResponse] = await Promise.all([
        api.policy.list({
          region: nextFilters.region,
          docType: nextFilters.docType,
          authority: nextFilters.authority,
          days: nextFilters.days,
          query: nextFilters.query,
          skip: reset ? 0 : current.length
        }),
        facets ? Promise.resolve(facets) : api.policy.facets()
      ])
      if (sequence !== policyRequest.current) return
      setFacets(facetResponse)
      setPolicyItems(reset ? response.items : mergeUniqueById(current, response.items, getArticleId))
      setPolicyTotal(response.total)
    } catch (cause) {
      if (sequence === policyRequest.current) setPolicyError(errorMessage(cause))
    } finally {
      if (sequence === policyRequest.current) setPolicyLoading(false)
    }
  }

  function updateFilters(patch: Partial<PolicyFilters>) {
    const next = { ...filters, ...patch }
    setFilters(next)
    setPolicyItems([])
    void loadPolicies(true, next, [])
  }

  async function loadRecommendations() {
    setRecommendationLoading(true)
    setRecommendationError(null)
    try {
      setRecommendations(await api.interests.recommendations())
    } catch (cause) {
      setRecommendationError(errorMessage(cause))
    } finally {
      setRecommendationLoading(false)
    }
  }

  function changeMode(next: Mode) {
    setMode(next)
    if (next === 'policy' && policyItems.length === 0 && !policyLoading) void loadPolicies(true)
    if (next === 'interests' && !recommendations && !recommendationLoading) void loadRecommendations()
  }

  async function acceptSuggestion(name: string) {
    const suggestion = recommendations?.suggestions.find((item) => item.name === name)
    if (!suggestion) return
    setAccepting(name)
    try {
      const response = await api.interests.accept(suggestion)
      setAccepted((current) => [...current, name])
      const domainResponse = await api.domains.list()
      setDomains(domainResponse.items)
      Taro.showToast({ title: response.message, icon: 'none', duration: 3500 })
    } catch (cause) {
      Taro.showToast({ title: errorMessage(cause), icon: 'none', duration: 2500 })
    } finally {
      setAccepting(null)
    }
  }

  /** 用户自填领域: 创建后自动发现信源, 内容在采集评分后陆续出现 */
  async function createCustomDomain() {
    const name = customName.trim()
    if (creatingCustom) return
    if (name.length < 2) {
      setCreateMessage('领域名称至少 2 个字符')
      return
    }
    setCreatingCustom(true)
    setCreateMessage(null)
    try {
      const response = await api.interests.accept({
        name,
        description: customDesc.trim(),
        keywords: {},
        auto_discover: true
      })
      const domainResponse = await api.domains.list()
      setDomains(domainResponse.items)
      setCustomName('')
      setCustomDesc('')
      setCreateMessage(`「${response.domain_name}」已创建，正在自动发现信源；新内容将在采集评分后陆续出现（约 1~2 小时）。可在首页领域卡片的右上角「⚙ 管理」中配置关键词与信源。`)
      Taro.showToast({ title: '领域已创建', icon: 'success', duration: 2000 })
    } catch (cause) {
      setCreateMessage(errorMessage(cause))
    } finally {
      setCreatingCustom(false)
    }
  }

  useReachBottom(() => {
    if (mode === 'search' && query && !searchLoading && searchItems.length < searchTotal) {
      void runSearch(false)
    }
    if (mode === 'policy' && !policyLoading && policyItems.length < policyTotal) {
      void loadPolicies(false)
    }
  })

  const regionOptions = ['全部地区', ...(facets?.regions || [])]
  const typeOptions = ['全部文种', ...(facets?.doc_types || [])]
  const authorityOptions = ['全部机关', ...(facets?.authorities || [])]

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>探索更多</Text>
          <Text className='hero-title'>发现</Text>
          <Text className='hero-subtitle'>找到一篇文章，也发现下一个值得关注的领域</Text>
        </View>

        <View className='segmented' aria-label='发现功能切换'>
          {([['search', '文章搜索'], ['policy', '新政速览'], ['interests', '领域推荐']] as const).map(([value, label]) => (
            <View
              key={value}
              className={`segmented-item ${mode === value ? 'segmented-item-active' : ''}`}
              hoverClass='pressable-hover'
              aria-pressed={mode === value}
              onClick={() => changeMode(value)}
            >{label}</View>
          ))}
        </View>

        {mode === 'search' && (
          <View className='discover-panel'>
            <View className='discover-search card'>
              <Input
                className='discover-search-input'
                value={searchInput}
                placeholder='搜索标题、摘要或正文'
                placeholderClass='input-placeholder'
                confirmType='search'
                maxlength={100}
                onInput={(event) => { setSearchInput(event.detail.value); setSearchError(null) }}
                onConfirm={submitSearch}
              />
              {searchInput && <Button className='discover-clear' aria-label='清空搜索' hoverClass='pressable-hover' onClick={clearSearch}>×</Button>}
              <Button className='button button-primary discover-search-submit' loading={searchLoading} hoverClass='button-hover' onClick={submitSearch}>搜索</Button>
            </View>
            {!query && <Text className='discover-search-tip'>输入至少 2 个字符，可按领域缩小范围</Text>}
            <View className='discover-domain-filter'>
              <DomainScroller domains={domains} value={domainId} onChange={changeDomain} />
            </View>

            {!query && (
              <View>
                <View className='section-heading'>
                  <Text className='section-title'>按领域浏览</Text>
                  <Text className='section-note'>{domains.length} 个活跃领域</Text>
                </View>
                {initialLoading ? (
                  <StateView loading />
                ) : searchError ? (
                  <StateView error={searchError} onRetry={bootstrap} />
                ) : domains.length === 0 ? (
                  <StateView empty emptyTitle='还没有活跃领域' emptyDescription='请先在 Web 端创建领域并配置信源，新内容随后会同步到这里。' />
                ) : (
                  <View className='discover-domain-grid'>
                    {domains.map((domain) => (
                      <View className='discover-domain-card card' hoverClass='pressable-hover' key={domain.id} onClick={() => selectDomainForHome(domain.id)}>
                        <Text className='discover-domain-manage' aria-label={`管理${domain.name}`}
                          onClick={(event) => { event.stopPropagation(); Taro.navigateTo({ url: `/pages/domain-manage/index?id=${domain.id}` }) }}>⚙ 管理</Text>
                        <Text className='discover-domain-name'>{domain.name}</Text>
                        {domain.description && <Text className='discover-domain-description'>{domain.description}</Text>}
                        <Text className='discover-domain-action'>浏览领域内容 ›</Text>
                      </View>
                    ))}
                  </View>
                )}
              </View>
            )}

            {query && (
              <View className='discover-results'>
                <View className='section-heading'>
                  <Text className='section-title'>“{query}”</Text>
                  <Text className='section-note'>找到 {searchTotal} 篇</Text>
                </View>
                {searchLoading && searchItems.length === 0 ? (
                  <StateView loading />
                ) : searchError && searchItems.length === 0 ? (
                  <StateView error={searchError} onRetry={() => runSearch(true)} />
                ) : searchItems.length === 0 ? (
                  <StateView empty emptyTitle='没有找到相关文章' emptyDescription='可尝试更短的关键词，或点击“全部”切换搜索范围。' actionText='清空并重新搜索' onAction={clearSearch} />
                ) : (
                  <>
                    {searchError && (
                      <View className='notice notice-error'>
                        <Text>{searchError}</Text>
                        <Text className='notice-retry' onClick={() => runSearch(searchItems.length >= searchTotal)}>重试</Text>
                      </View>
                    )}
                    <View className='list-gap'>
                      {searchItems.map((article) => <ArticleCard key={getArticleId(article)} article={article} />)}
                    </View>
                    <View className='list-footer'>
                      {searchLoading ? '正在加载更多…' : searchItems.length < searchTotal ? '继续上拉加载更多' : `已显示全部 ${searchTotal} 条结果`}
                    </View>
                  </>
                )}
              </View>
            )}
          </View>
        )}

        {mode === 'policy' && (
          <View className='discover-panel'>
            <View className='discover-policy-filters card'>
              <View className='discover-filter-row'>
                <Picker
                  range={regionOptions}
                  value={filters.region ? regionOptions.indexOf(filters.region) : 0}
                  onChange={(event) => updateFilters({ region: regionOptions[Number(event.detail.value)] === '全部地区' ? '' : regionOptions[Number(event.detail.value)] })}
                >
                  <View className='discover-filter-picker'>{filters.region || '全部地区'}⌄</View>
                </Picker>
                <Picker
                  range={typeOptions}
                  value={filters.docType ? typeOptions.indexOf(filters.docType) : 0}
                  onChange={(event) => updateFilters({ docType: typeOptions[Number(event.detail.value)] === '全部文种' ? '' : typeOptions[Number(event.detail.value)] })}
                >
                  <View className='discover-filter-picker'>{filters.docType || '全部文种'}⌄</View>
                </Picker>
                <Picker
                  range={TIME_OPTIONS.map((item) => item.label)}
                  value={Math.max(0, TIME_OPTIONS.findIndex((item) => item.days === filters.days))}
                  onChange={(event) => updateFilters({ days: TIME_OPTIONS[Number(event.detail.value)].days })}
                >
                  <View className='discover-filter-picker'>{TIME_OPTIONS.find((item) => item.days === filters.days)?.label}⌄</View>
                </Picker>
              </View>
              <Picker
                range={authorityOptions}
                value={filters.authority ? authorityOptions.indexOf(filters.authority) : 0}
                onChange={(event) => updateFilters({ authority: authorityOptions[Number(event.detail.value)] === '全部机关' ? '' : authorityOptions[Number(event.detail.value)] })}
              >
                <View className='discover-authority-picker'>{filters.authority || '全部发文机关'}⌄</View>
              </Picker>
              <View className='discover-policy-keyword'>
                <Input
                  className='input'
                  value={policyKeyword}
                  placeholder='标题 / 文号 / 机关'
                  placeholderClass='input-placeholder'
                  onInput={(event) => setPolicyKeyword(event.detail.value)}
                  onConfirm={() => updateFilters({ query: policyKeyword.trim() })}
                />
                <Button className='button button-secondary' onClick={() => updateFilters({ query: policyKeyword.trim() })}>筛选</Button>
              </View>
              {(filters.region || filters.docType || filters.authority || filters.days || filters.query) && (
                <Button className='button button-ghost discover-reset' onClick={() => {
                  setPolicyKeyword('')
                  updateFilters(INITIAL_FILTERS)
                }}>重置全部条件</Button>
              )}
            </View>

            <View className='section-heading'>
              <Text className='section-title'>政策文件</Text>
              <Text className='section-note'>最新发布 · {policyTotal} 份</Text>
            </View>
            {policyLoading && policyItems.length === 0 ? (
              <StateView loading />
            ) : policyError && policyItems.length === 0 ? (
              <StateView error={policyError} onRetry={() => loadPolicies(true)} />
            ) : policyItems.length === 0 ? (
              <StateView
                empty
                emptyTitle='没有符合条件的政策文件'
                emptyDescription='可减少筛选条件，或尝试更短的关键词。'
                actionText='重置全部条件'
                onAction={() => { setPolicyKeyword(''); updateFilters(INITIAL_FILTERS) }}
              />
            ) : (
              <>
                {policyError && (
                  <View className='notice notice-error'>
                    <Text>{policyError}</Text>
                    <Text className='notice-retry' onClick={() => loadPolicies(policyItems.length >= policyTotal)}>重试</Text>
                  </View>
                )}
                <View className='list-gap'>
                  {policyItems.map((article) => <ArticleCard key={getArticleId(article)} article={article} />)}
                </View>
                <View className='list-footer'>
                  {policyLoading ? '正在加载更多…' : policyItems.length < policyTotal ? '继续上拉加载更多' : `已显示全部 ${policyTotal} 份政策`}
                </View>
              </>
            )}
          </View>
        )}

        {mode === 'interests' && (
          <View className='discover-panel'>
            {domains.length > 0 && (
              <View className='discover-mydomains card'>
                <Text className='section-title'>我的领域（{domains.length}）</Text>
                <Text className='discover-custom-tip'>点击进入管理：改关键词 / 启停信源 / 重新发现</Text>
                <View className='discover-mydomain-list'>
                  {domains.map((domain) => (
                    <View className='discover-mydomain' key={domain.id}
                      hoverClass='pressable-hover'
                      onClick={() => Taro.navigateTo({ url: `/pages/domain-manage/index?id=${domain.id}` })}>
                      <View className='discover-mydomain-info'>
                        <Text className='discover-mydomain-name'>{domain.name}</Text>
                        {domain.description && <Text className='discover-mydomain-desc'>{domain.description}</Text>}
                      </View>
                      <Text className='discover-mydomain-manage'>管理 ›</Text>
                    </View>
                  ))}
                </View>
              </View>
            )}

            <View className='discover-custom card'>
              <Text className='section-title'>自建领域</Text>
              <Text className='discover-custom-tip'>输入你关注的领域，系统会自动发现信源并持续抓取评分</Text>
              <View className='field'>
                <Text className='field-label'>领域名称</Text>
                <Input
                  className='input'
                  value={customName}
                  placeholder='如：新能源汽车、跨境电商'
                  placeholderClass='input-placeholder'
                  maxlength={40}
                  onInput={(event) => { setCustomName(event.detail.value); setCreateMessage(null) }}
                />
              </View>
              <View className='field'>
                <Text className='field-label'>描述（可选）</Text>
                <Input
                  className='input'
                  value={customDesc}
                  placeholder='补充说明关注的范围与重点'
                  placeholderClass='input-placeholder'
                  maxlength={200}
                  onInput={(event) => { setCustomDesc(event.detail.value); setCreateMessage(null) }}
                />
              </View>
              <Button
                className='button button-primary button-block'
                loading={creatingCustom}
                disabled={creatingCustom || customName.trim().length === 0}
                hoverClass='button-hover'
                onClick={createCustomDomain}
              >创建领域并发现信源</Button>
              {createMessage && <Text className='discover-create-message'>{createMessage}</Text>}
            </View>

            <View className='notice'>推荐依据是近 14 天的文章点击、搜索与质量反馈。这里推荐的是可创建的新领域，不是文章推荐。</View>
            {recommendationLoading ? (
              <StateView loading />
            ) : recommendationError ? (
              <StateView error={recommendationError} onRetry={loadRecommendations} />
            ) : !recommendations || recommendations.suggestions.length === 0 ? (
              <StateView
                empty
                emptyTitle='暂时没有可推荐的新领域'
                emptyDescription={recommendations?.reason || '继续阅读、搜索和反馈后，推荐会更准确。'}
                actionText='重新分析'
                onAction={loadRecommendations}
              />
            ) : (
              <View className='list-gap'>
                {recommendations.suggestions.map((suggestion) => (
                  <View className='discover-recommendation card' key={suggestion.name}>
                    <Text className='discover-recommendation-name'>{suggestion.name}</Text>
                    <Text className='discover-recommendation-description'>{suggestion.description}</Text>
                    {suggestion.rationale && <Text className='discover-recommendation-reason'>依据：{suggestion.rationale}</Text>}
                    <View className='discover-keywords'>
                      {Object.keys(suggestion.keywords).slice(0, 6).map((keyword) => <Text key={keyword}>{keyword}</Text>)}
                    </View>
                    <Button
                      className='button button-primary button-block'
                      loading={accepting === suggestion.name}
                      disabled={accepted.includes(suggestion.name) || accepting !== null}
                      onClick={() => acceptSuggestion(suggestion.name)}
                    >
                      {accepted.includes(suggestion.name) ? '已创建，等待采集评分' : '创建领域并发现信源'}
                    </Button>
                  </View>
                ))}
              </View>
            )}
          </View>
        )}
      </View>
    </View>
  )
}
