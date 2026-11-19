import { ScrollView, Text, View } from '@tarojs/components'
import type { Domain } from '../../types/api'
import './index.css'

interface Props {
  domains: Domain[]
  value: number | null
  onChange: (domainId: number | null) => void
}

export default function DomainScroller({ domains, value, onChange }: Props) {
  return (
    <ScrollView scrollX enhanced showScrollbar={false} className='domain-scroller'>
      <View className='domain-track'>
        <View
          className={`domain-chip ${value === null ? 'domain-chip-active' : ''}`}
          hoverClass='domain-chip-hover'
          aria-label='全部领域'
          aria-checked={value === null}
          onClick={() => onChange(null)}
        >
          <Text>全部</Text>
        </View>
        {domains.map((domain) => (
          <View
            key={domain.id}
            className={`domain-chip ${value === domain.id ? 'domain-chip-active' : ''}`}
            hoverClass='domain-chip-hover'
            aria-label={domain.name}
            aria-checked={value === domain.id}
            onClick={() => onChange(domain.id)}
          >
            <Text>{domain.name}</Text>
          </View>
        ))}
      </View>
    </ScrollView>
  )
}
