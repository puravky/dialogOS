const paths = {
  compare: "M4 5h6v12H4zM14 7h6v12h-6zM7 2h10l-2 2M17 22H7l2-2",
  explore: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm5 5-3 7-7 3 3-7Z",
  challenge: "M2 18h20M5 15a7 7 0 0 1 14 0M12 2v3M3 6l2 2M21 6l-2 2M8 21h8",
  web: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm0 0c-6 5-6 15 0 20 6-5 6-15 0-20ZM2 12h20",
  options: "M3 7h9m5 0h4M3 17h4m5 0h9M17 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM12 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  pages: "M7 3h13v15H7zM4 7v14h12M10 8h7m-7 4h4",
};

export function ResearchIcon({ name }: { name: keyof typeof paths }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name]} />
    </svg>
  );
}
