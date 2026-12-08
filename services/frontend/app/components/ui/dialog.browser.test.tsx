import { expect, test } from "vitest"
import { render } from "vitest-browser-react"

import { Dialog, DialogContent, DialogTitle } from "~/components/ui/dialog"
import type { Language } from "~/i18n/config"

import { TestProviders } from "../../../tests/utils/providers"

async function openDialog(language: Language) {
  return render(
    <TestProviders language={language}>
      <Dialog open>
        <DialogContent>
          <DialogTitle>Tiêu đề</DialogTitle>
        </DialogContent>
      </Dialog>
    </TestProviders>
  )
}

test.each([
  ["vi", "Đóng"],
  ["en", "Close"],
] as const)(
  "the close button of a dialog is labelled in %s",
  async (language, label) => {
    const screen = await openDialog(language)

    await expect
      .element(screen.getByRole("button", { name: label }))
      .toBeVisible()
  }
)
