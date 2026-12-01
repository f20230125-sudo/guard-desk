"use client";

/**
 * The office on the Live and fix pages. The 3D room (three.js) is its own chunk, fetched only on
 * the pages that show it; until it arrives, a quiet placeholder of the same shape holds the space.
 */
import dynamic from "next/dynamic";

export const Office = dynamic(() => import("./Room3D"), {
  ssr: false,
  loading: () => <div className="room3d mx-auto w-full max-w-[1040px] animate-pulse rounded-3xl bg-sunken" aria-label="Opening the office" role="img" />,
});
