interface Props {
  page: number
  size: number
  total: number
  onChange: (page: number) => void
}

export default function Pager({ page, size, total, onChange }: Props) {
  const pages = Math.max(1, Math.ceil(total / size))
  return (
    <div className="pager">
      <button disabled={page <= 1} onClick={() => onChange(page - 1)}>
        ‹ Trước
      </button>
      <span>
        Trang {page}/{pages} · {total} dòng
      </span>
      <button disabled={page >= pages} onClick={() => onChange(page + 1)}>
        Sau ›
      </button>
    </div>
  )
}
