import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * Text of a document that somebody else may have written, so it is shown but never acted on:
 * HTML stays text, and there are no links to click or images to load from other servers.
 */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={["a", "img"]}
        unwrapDisallowed
        components={{
          // Wide tables scroll on their own instead of widening the page.
          table: ({ children }) => (
            <div className="overflow-x-auto">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
