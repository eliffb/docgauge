"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs, type PageProps, type TextContent } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";
import { findQuote } from "@/lib/quote";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

type CustomTextRenderer = NonNullable<PageProps["customTextRenderer"]>;

// Outside the component: a new object on every render would load the file again.
const OPTIONS = {
  cMapUrl: "/pdfjs/cmaps/",
  iccUrl: "/pdfjs/iccs/",
  standardFontDataUrl: "/pdfjs/standard_fonts/",
  wasmUrl: "/pdfjs/wasm/",
};

function escape(text: string) {
  return text.replace(
    /[&<>"']/g,
    (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]!,
  );
}

/**
 * One page of a PDF. With a quote, the text that holds it is marked, as far as the page has a
 * text layer: a scanned page has none, its text came from OCR.
 */
export default function PdfPage({
  url,
  page,
  quote,
  onQuote,
}: {
  url: string;
  page: number;
  quote?: string | null;
  onQuote?: (marked: boolean) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number>();
  const [marked, setMarked] = useState<Set<number>>(new Set());

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(container.current!);
    return () => observer.disconnect();
  }, []);

  const findMarks = useCallback(
    ({ items }: TextContent) => {
      if (!quote) return setMarked(new Set());
      const pieces = items.map((item) => ("str" in item ? item.str : ""));
      const found = findQuote(pieces, quote);
      setMarked(new Set(found ?? []));
      onQuote?.(found !== null);
    },
    [quote, onQuote],
  );
  const renderText = useCallback<CustomTextRenderer>(
    ({ str, itemIndex }) => (marked.has(itemIndex) ? `<mark>${escape(str)}</mark>` : escape(str)),
    [marked],
  );
  const scrollToMark = useCallback(() => {
    container.current?.querySelector("mark")?.scrollIntoView({ block: "nearest" });
  }, []);

  return (
    <div ref={container}>
      <Document
        file={url}
        options={OPTIONS}
        loading="Loading…"
        error="The PDF cannot be shown here."
        externalLinkTarget="_blank"
        externalLinkRel="noopener noreferrer"
      >
        {width && (
          <Page
            pageNumber={page}
            width={width}
            loading="Loading…"
            onGetTextSuccess={findMarks}
            customTextRenderer={quote ? renderText : undefined}
            onRenderTextLayerSuccess={marked.size > 0 ? scrollToMark : undefined}
          />
        )}
      </Document>
    </div>
  );
}
