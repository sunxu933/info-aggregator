import { redirect } from 'next/navigation'

export default function MonitorPage() {
  redirect('/settings?tab=monitor')
}
