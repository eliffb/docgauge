"use client";

import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

// Outside the component: a new object on every render would load the file again.
const OPTIONS = {
  cMapUrl: "/pdfjs/cmaps/",
  iccUrl: "/pdfjs/iccs/",
  standardFontDataUrl: "/pdfjs/standard_fonts/",
  wasmUrl: "/pdfjs/wasm/",
};

export default function PdfPage({ url, page }: { url: string; page: number }) {
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number>();

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(container.current!);
    return () => observer.disconnect();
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
        {width && <Page pageNumber={page} width={width} loading="Loading…" />}
      </Document>
    </div>
  );
}
