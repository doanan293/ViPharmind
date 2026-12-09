import { useMemo } from "react"
import { type Components, Streamdown } from "streamdown"
import "streamdown/styles.css"
import "katex/dist/katex.min.css"

import { CitationMarker } from "~/features/chat/components/CitationMarker"

import { toCiteRefMarkup } from "../lib/cite-markers"
import { streamdownPlugins } from "../lib/streamdown-config"

const allowedTags = { "cite-ref": ["index"] }
const literalTagContent = ["cite-ref"]
const components: Components = { "cite-ref": CitationMarker }
// While streaming, remend would complete a dangling "[1" into a placeholder link (rendered as a
// button by link safety); citations use that syntax, so "[n" stays text until "]" arrives.
// remend keeps its link handler while either `links` or `images` is enabled, so both are off.
const remendOptions = { links: false, images: false }

/** Props of `AnswerMarkdown`: the answer text and whether it is still streaming. */
export type AnswerMarkdownProps = {
  text: string
  streaming: boolean
}

/**
 * Renders an answer's Markdown with Streamdown and turns each complete `[n]` marker into a
 * citation badge. Must sit inside a `MessageCitationsProvider` for the badges to resolve.
 */
export function AnswerMarkdown({ text, streaming }: AnswerMarkdownProps) {
  const markup = useMemo(() => toCiteRefMarkup(text), [text])
  return (
    <Streamdown
      className="text-sm leading-relaxed"
      mode={streaming ? "streaming" : "static"}
      isAnimating={streaming}
      plugins={streamdownPlugins}
      remend={remendOptions}
      allowedTags={allowedTags}
      literalTagContent={literalTagContent}
      components={components}
    >
      {markup}
    </Streamdown>
  )
}
