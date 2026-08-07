'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'

export default function DomainsPage() {
  const router = useRouter()

  useEffect(() => {
    router.replace('/settings?tab=domains')
  }, [router])

  return null
}
