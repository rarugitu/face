import { useEffect, useRef } from "react";
import { type To, useLocation, useMatch, useNavigate } from "react-router";
import type { FaceDetails } from "../api";
import { faceIn, momentIn, withMoment, withoutMoment } from "./movieTimes";

/** Goes with each link to a photo, so that closing the photo can go back instead of forward. */
export const FROM_LIST = { fromList: true };

/** The link to a photo in a grid. */
export const linkId = (photo: number) => `photo-${String(photo)}`;

/** The moment at which a movie opens, and a way to remember another one. */
export interface ChosenMoment {
  /** In thousandths of a second, if the address has one. */
  at: number | undefined;
  /** The face that it is about. */
  face: number | undefined;
  /** Null forgets it. */
  onChoose: (face: FaceDetails | null) => void;
}

/** Where the keyboard goes when the viewer closes: to the last photo, or to the page's title. */
export function focusPhoto(id: number, otherwise = id) {
  const link =
    document.getElementById(linkId(id)) ??
    document.getElementById(linkId(otherwise));
  (link ?? document.querySelector<HTMLElement>("main h1"))?.focus();
}

/**
 * Keeps the open photo in the web address, on top of the page that lists the photos. `list` is the
 * address of that page, and `photos` the start of the address of each photo. What follows the `?`,
 * such as a search, stays the same. Only the moment at which a movie opens goes with that movie.
 */
export function useViewer(list: string, photos: string) {
  const match = useMatch(`${photos}/:photoId`);
  const { search, state } = useLocation() as { search: string; state: unknown };
  const navigate = useNavigate();
  const closing = useRef(false); // going back takes a moment, and twice would be too far
  const isOpen = match !== null;
  useEffect(() => {
    closing.current = false;
  }, [isOpen]);

  const addressOf = (
    id: number,
    at: number | null = null,
    face?: number,
  ): To => ({
    pathname: `${photos}/${String(id)}`,
    search: withMoment(search, at, face),
  });
  const id = match ? Number(match.params.photoId) : undefined;
  const moment: ChosenMoment = {
    at: momentIn(search),
    face: faceIn(search),
    // In the address, so that it is still there after coming back from the page of a person.
    onChoose: (face) => {
      if (id === undefined || closing.current) return;
      const to = addressOf(id, face?.seen_from_ms, face?.id);
      void navigate(to, { replace: true, state });
    },
  };
  return {
    /** Undefined when no photo is open, and not a number when the address makes no sense. */
    id,
    moment,
    addressOf,
    /** Shows another photo. Going back in the browser still leads to the list. */
    move: (id: number) => {
      if (!closing.current)
        void navigate(addressOf(id), { replace: true, state });
    },
    close: () => {
      if (closing.current) return;
      closing.current = true;
      const fromList =
        typeof state === "object" && state !== null && "fromList" in state;
      if (fromList) void navigate(-1);
      else
        void navigate(
          { pathname: list, search: withoutMoment(search) },
          { replace: true },
        );
    },
  };
}
