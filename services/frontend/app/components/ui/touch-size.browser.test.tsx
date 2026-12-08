import { expect, test } from "vitest"
import { render } from "vitest-browser-react"

import { Button } from "~/components/ui/button"
import { Input } from "~/components/ui/input"

// A touch screen needs 44 px targets (h-11). Chromium here reports a fine pointer, so the
// test pins the utility that applies on a coarse one, which is the whole customization.
const TOUCH_HEIGHT = "pointer-coarse:h-11"

test("the default button is 44 px high on touch screens", async () => {
  const screen = await render(<Button>Gửi</Button>)

  await expect
    .element(screen.getByRole("button", { name: "Gửi" }))
    .toHaveClass(TOUCH_HEIGHT)
})

test("the input is 44 px high on touch screens", async () => {
  const screen = await render(<Input aria-label="Email" />)

  await expect.element(screen.getByLabelText("Email")).toHaveClass(TOUCH_HEIGHT)
})
