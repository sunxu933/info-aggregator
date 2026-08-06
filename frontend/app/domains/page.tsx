import { redirect } from 'next/navigation'

export default function DomainsPage() {
  redirect('/settings?tab=domains')
}
