import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// No raw HTML (no rehype-raw) and react-markdown's default URL sanitising: Claude's text is untrusted.
const components = {
  a: ({ node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
}

export default function Markdown({ text }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{text}</ReactMarkdown>
    </div>
  )
}
