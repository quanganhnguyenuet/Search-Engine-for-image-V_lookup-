"use client";

import { type KeyboardEvent, type ReactNode, useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { imageUrl } from "@/lib/admin";

export type ViewerImage = { asset_id: string; description?: string | null; page_url?: string | null };

/** A product's images large, one at a time: ← → move, Esc closes. ``actions`` sits under the
 * picture; ``onKey`` gets the other keys. A native dialog keeps the focus inside. */
export function ImageViewer({
  images,
  index,
  title,
  onIndex,
  onClose,
  actions,
  onKey,
}: {
  images: ViewerImage[];
  index: number | null;
  title: string;
  onIndex: (index: number) => void;
  onClose: () => void;
  actions?: (image: ViewerImage) => ReactNode;
  onKey?: (event: KeyboardEvent, image: ViewerImage) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const open = index !== null && !!images[index];

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  const image = open ? images[index] : null;
  const move = (step: number) => {
    if (index !== null) onIndex((index + step + images.length) % images.length);
  };

  return (
    <dialog
      ref={dialog}
      aria-label={`Ảnh của ${title}`}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      onKeyDown={(event) => {
        if (!image) return;
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          move(event.key === "ArrowLeft" ? -1 : 1);
        } else onKey?.(event, image);
      }}
      className="m-auto w-[min(60rem,calc(100vw-1rem))] rounded-lg border bg-surface p-0 text-foreground backdrop:bg-black/80"
    >
      {image && (
        <div className="flex max-h-[92dvh] flex-col">
          <div className="flex items-center gap-3 border-b px-4 py-2">
            <p className="min-w-0 flex-1 truncate text-sm font-medium">
              {title}
              <span className="ml-2 font-normal tabular-nums text-muted-foreground">
                Ảnh {index! + 1}/{images.length}
              </span>
            </p>
            <Button variant="outline" onClick={onClose} autoFocus>
              Đóng
            </Button>
          </div>
          <div className="relative flex min-h-0 flex-1 items-center justify-center bg-white">
            {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary */}
            <img key={image.asset_id} src={imageUrl(image.asset_id)} alt={image.description ?? `Ảnh ${index! + 1} của ${title}`} className="max-h-[62dvh] w-full object-contain" />
            {images.length > 1 && (
              <>
                {([-1, 1] as const).map((step) => (
                  <button
                    key={step}
                    type="button"
                    onClick={() => move(step)}
                    aria-label={step < 0 ? "Ảnh trước" : "Ảnh sau"}
                    className={`absolute top-1/2 flex size-11 -translate-y-1/2 items-center justify-center rounded-full bg-slate-900/70 text-white hover:bg-slate-900/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand ${step < 0 ? "left-2" : "right-2"}`}
                  >
                    <svg viewBox="0 0 16 16" className="size-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d={step < 0 ? "M10 3.5 5.5 8l4.5 4.5" : "M6 3.5 10.5 8 6 12.5"} />
                    </svg>
                  </button>
                ))}
              </>
            )}
          </div>
          <div className="flex flex-col gap-2 border-t px-4 py-3 text-sm">
            {actions?.(image)}
            {image.description && <p className="line-clamp-2 text-xs text-muted-foreground">{image.description}</p>}
            <p className="flex flex-wrap gap-x-4 text-xs">
              <a href={imageUrl(image.asset_id)} target="_blank" rel="noreferrer" className="text-brand underline-offset-4 hover:underline">
                Mở ảnh gốc
              </a>
              {image.page_url && (
                <a href={image.page_url} target="_blank" rel="noreferrer" className="text-brand underline-offset-4 hover:underline">
                  Mở trang nguồn
                </a>
              )}
            </p>
          </div>
        </div>
      )}
    </dialog>
  );
}
