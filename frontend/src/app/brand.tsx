export function Mark() {
  return (
    <svg viewBox="0 0 48 44" width="44" height="40" aria-hidden="true" fill="currentColor">
      <circle cx="24" cy="12" r="9" fill="#d86a33" />
      <path d="M3 10Q15 11 23 23V29C17 22 11 19 3 18ZM45 10Q33 11 25 23V29C31 22 37 19 45 18Z" />
      <path d="M3 21Q14 22 23 32V39Q15 31 3 30ZM45 21Q34 22 25 32V39Q33 31 45 30Z" />
    </svg>
  );
}

export function Brand() {
  return <div className="wordmark"><Mark />dialogOS</div>;
}
