import { api } from '../api.ts'
import SettingsForm from '../components/SettingsForm.tsx'
import { useLoad } from '../util.ts'

export default function DefaultSettingsPage() {
  const { data, error, setData } = useLoad(() => api.getDefaults(), [])

  return (
    <>
      <h2>Cấu hình mặc định</h2>
      <p className="muted">Áp dụng cho mọi user, trừ những trường user đó được ghi đè riêng.</p>
      {error && <p className="error">{error}</p>}
      {data && (
        <SettingsForm
          value={data}
          onSave={async (patch) => setData(await api.patchDefaults(patch))}
        />
      )}
    </>
  )
}
