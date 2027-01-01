/** What a sentence is about. The library calls all of them photos, but people do not. */
export type Kinds = "photos" | "movies" | "both";

/** From how many there are, movies included, and how many of those are movies. */
export function kindsOf(count: number, movies = 0): Kinds {
  if (movies === 0) return "photos";
  return movies < count ? "both" : "movies";
}
