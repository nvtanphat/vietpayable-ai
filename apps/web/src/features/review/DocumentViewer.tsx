import { useState } from "react";

export interface EvidenceBox {
  key: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

interface Props {
  filename: string;
  xmlText: string | null;
  previewUrl: string | null;
  pageNum: number;
  pageCount: number;
  zoom: number;
  boxes: EvidenceBox[];
  activeField: string | null;
  onPageChange: (next: number) => void;
  onZoomChange: (next: number) => void;
  onDownload: () => void;
}

export function DocumentViewer({
  filename,
  xmlText,
  previewUrl,
  pageNum,
  pageCount,
  zoom,
  boxes,
  activeField,
  onPageChange,
  onZoomChange,
  onDownload,
}: Props) {
  const [imgSize, setImgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const visibleBoxes = activeField ? boxes.filter((b) => b.key === activeField) : [];

  return (
    <div className="viewer-card">
      <div className="viewer-toolbar">
        <div className="viewer-ctrl">
          <button
            className="vbtn"
            aria-label="Trang trước"
            disabled={pageNum <= 1 || xmlText !== null}
            onClick={() => onPageChange(pageNum - 1)}
          >
            &lsaquo;
          </button>
          <span style={{ fontVariantNumeric: "tabular-nums" }}>
            {pageNum} / {pageCount}
          </span>
          <button
            className="vbtn"
            aria-label="Trang sau"
            disabled={pageNum >= pageCount || xmlText !== null}
            onClick={() => onPageChange(pageNum + 1)}
          >
            &rsaquo;
          </button>
        </div>
        <div className="viewer-ctrl">
          <button className="vbtn" aria-label="Thu nhỏ" onClick={() => onZoomChange(Math.max(60, zoom - 20))}>
            &minus;
          </button>
          <span className="zoom-pill">{zoom}%</span>
          <button className="vbtn" aria-label="Phóng to" onClick={() => onZoomChange(Math.min(180, zoom + 20))}>
            +
          </button>
          <button className="vbtn" aria-label="Vừa khung" onClick={() => onZoomChange(100)}>
            1:1
          </button>
        </div>
        <div className="viewer-ctrl">
          <button className="vbtn" aria-label="Tải chứng từ gốc" onClick={onDownload}>
            &#8595;
          </button>
          <button className="vbtn" aria-label="In chứng từ" onClick={() => window.print()}>
            &#9113;
          </button>
        </div>
      </div>

      {xmlText !== null ? (
        <pre className="xml-pre">{xmlText}</pre>
      ) : previewUrl ? (
        <div className="viewer-stage">
          <div className="doc-sheet" style={{ width: `${zoom}%` }}>
            <img
              src={previewUrl}
              alt={filename}
              onLoad={(e) => setImgSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              style={{ width: "100%", height: "auto", display: "block" }}
            />
            {imgSize.w > 0 && visibleBoxes.length > 0 && (
              <>
                <svg
                  viewBox={`0 0 ${imgSize.w} ${imgSize.h}`}
                  style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
                >
                  {visibleBoxes.map((b, i) => (
                    <rect
                      key={`${b.key}-${i}`}
                      x={b.x}
                      y={b.y}
                      width={Math.max(8, b.w)}
                      height={Math.max(8, b.h)}
                      fill="rgba(31, 110, 67, 0.16)"
                      stroke="#1f6e43"
                      strokeWidth={Math.max(3, imgSize.w * 0.0028)}
                      rx="3"
                    />
                  ))}
                </svg>
                {(() => {
                  const b = visibleBoxes[0];
                  const placeAbove = (b.y / imgSize.h) > 0.08;
                  const leftPct = Math.min(82, Math.max(1, (b.x / imgSize.w) * 100));
                  const topPct = placeAbove
                    ? Math.max(0.5, (b.y / imgSize.h) * 100)
                    : Math.min(94, ((b.y + b.h) / imgSize.h) * 100);
                  return (
                    <span
                      style={{
                        position: "absolute",
                        left: `${leftPct}%`,
                        top: `${topPct}%`,
                        transform: placeAbove ? "translateY(calc(-100% - 4px))" : "translateY(4px)",
                        background: "#1f6e43",
                        color: "#ffffff",
                        fontSize: "11px",
                        fontWeight: 600,
                        lineHeight: 1.2,
                        padding: "3px 7px",
                        borderRadius: "4px",
                        whiteSpace: "nowrap",
                        pointerEvents: "none",
                        boxShadow: "0 1px 4px rgba(0, 0, 0, 0.22)",
                        zIndex: 4,
                      }}
                    >
                      {b.label}
                    </span>
                  );
                })()}
              </>
            )}
          </div>
        </div>
      ) : (
        <div style={{ padding: 28, color: "#5d6864" }}>Đang tải bản xem trước chứng từ...</div>
      )}
    </div>
  );
}
