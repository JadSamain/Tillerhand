import { createElement as h } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// Plain JS (no JSX) so node --test can render it. Claude's text is untrusted: no raw HTML (no rehype-raw),
// react-markdown's default URL sanitising, and images as links so nothing is fetched without a click.
const link = (href, children) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, children)
const components = {
  a: ({ href, children }) => link(href, children),
  img: ({ alt, src }) => link(src, alt || src),
}

export default function Markdown({ text }) {
  return h('div', { className: 'markdown' }, h(ReactMarkdown, { remarkPlugins: [remarkGfm], components }, text))
}
