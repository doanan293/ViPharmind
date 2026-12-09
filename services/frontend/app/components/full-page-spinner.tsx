import { Spinner } from "~/components/ui/spinner"

/** A centred spinner for a page whose first data has not arrived yet. */
export function FullPageSpinner() {
  return (
    <div className="flex h-full min-h-40 items-center justify-center text-muted-foreground">
      <Spinner />
    </div>
  )
}
