/** Stands in for a screen until its work package is implemented. */
export function ComingSoonPage({ title }: { title: string }) {
  return (
    <section className="rounded-xl border border-dashed border-line bg-white py-16 text-center">
      <h1 className="text-xl font-bold">{title}</h1>
      <p className="mt-2 text-sm text-muted">This page is not available yet.</p>
    </section>
  )
}
