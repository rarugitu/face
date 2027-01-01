import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Link, type To, useLocation, useParams } from "react-router";
import {
  chooseFavourite,
  forgetFavourite,
  getLookalikeGroup,
  keepAllPhotos,
  keepPhoto,
  type LookalikeFile,
  type LookalikePhoto,
  type Lookalikes,
  RequestFailed,
} from "../api";
import { FaceLink } from "../parts/FaceLink";
import { Page } from "../parts/Page";
import { PhotoGrid } from "../parts/PhotoGrid";
import { PhotoViewer } from "../parts/PhotoViewer";
import { ToggleButton } from "../parts/ToggleButton";
import { useAnswer } from "../parts/useAnswer";
import { useKeysSetting } from "../parts/useKeysSetting";
import { linkId, useViewer } from "../parts/useViewer";
import { language, text } from "../text";
import { NotFoundPage } from "./NotFoundPage";

const NEXT_GROUP = "next-group";
const OUTCOME = "outcome";

/** Photos that look alike. The address holds the number of any of them. */
export function LookalikeGroupPage(props: { onLoggedOut: () => void }) {
  const { photoId = "" } = useParams();
  if (!/^[1-9]\d{0,14}$/.test(photoId)) return <NotFoundPage />;
  // The key starts from nothing when someone goes on to the next group.
  return (
    <OneGroup
      key={photoId}
      id={Number(photoId)}
      onLoggedOut={props.onLoggedOut}
    />
  );
}

const isKept = ({ choice }: LookalikePhoto) => choice === "kept";
const isFavourite = ({ choice }: LookalikePhoto) => choice === "favourite";

/** What people have to know about the group, or do in it. */
function describeState(group: Lookalikes): string {
  const { states } = text.lookalikes;
  const undecided = group.photos.filter((photo) => !isKept(photo));
  if (group.state === "decided") return states.decided;
  if (group.state === "kept")
    return undecided.length > 0 ? states.oneLeft : states.kept;
  const favourites = undecided.filter(isFavourite).length;
  if (favourites > 1) return states.severalFavourites;
  if (favourites === 1)
    return undecided.some(({ choice }) => choice === null)
      ? states.newPhotos
      : undecided.some((photo) => photo.new_files)
        ? states.newFiles
        : states.fileGone;
  return undecided.some(({ choice }) => choice === "other")
    ? states.favouriteGone
    : states.open;
}

const timeOf = (takenAt: string) =>
  // With seconds, because shots can follow right after each other.
  new Date(takenAt).toLocaleString(language, {
    dateStyle: "medium",
    timeStyle: "medium",
  });

/** Sends one change at a time, and then looks at the group again. */
function useChoosing(look: () => Promise<void>, onLoggedOut: () => void) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [said, setSaid] = useState<string>();
  const working = useRef(false);

  async function change(send: () => Promise<void>, says: string) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setProblem(undefined);
    setSaid(undefined);
    try {
      await send();
      setSaid(says);
    } catch (error) {
      if (!(error instanceof RequestFailed)) throw error;
      if (error.status === 401) {
        onLoggedOut();
        return;
      }
      const isOld = [403, 404, 409, 422].includes(error.status);
      setProblem(isOld ? text.changedMeanwhile : text.serverProblem);
    }
    // No other change before the group is here again, because it is about what that shows.
    await look();
    working.current = false;
    setBusy(false);
  }
  return { busy, problem, said, change };
}

function FileFacts(props: { file: LookalikeFile }) {
  const { path, uploaded, size } = props.file;
  return (
    <span className="path">
      {path}{" "}
      <small>
        {text.size(size)}
        {uploaded && `, ${text.inUploads}`}
      </small>
    </span>
  );
}

/** What tells this photo from the others, and the buttons to choose it. */
function PhotoChoice(props: {
  photo: LookalikePhoto;
  number: number;
  /** Nobody has seen it next to the favourite. */
  isNew: boolean;
  busy: boolean;
  onFavourite: () => void;
  onKeep: () => void;
  onFile: (file: number) => void;
}) {
  const { photo, number, busy } = props;
  const { files, choice } = photo;
  const { favourite, keepToo, buttonFor } = text.lookalikes;
  return (
    <div className="about-photo">
      <h3>{text.lookalikes.photoNumber(number)}</h3>
      {props.isNew && <strong>{text.lookalikes.isNew}</strong>}
      <span>{photo.taken_at ? timeOf(photo.taken_at) : text.withoutDate}</span>
      <span>{text.pixels(photo.width, photo.height)}</span>
      <span>{text.lookalikes.faces(photo.faces)}</span>
      {files.length === 0 && <span>{text.noFile("photo")}</span>}
      {choice === "favourite" && files.length > 1 ? (
        <fieldset>
          <legend>{text.lookalikes.whichFile}</legend>
          {files.map((file) => (
            <label key={file.id} className="choice">
              <input
                type="radio"
                name={`stays-${String(photo.id)}`}
                checked={file.stays}
                aria-disabled={busy}
                onChange={() => {
                  props.onFile(file.id);
                }}
              />
              <FileFacts file={file} />
            </label>
          ))}
        </fieldset>
      ) : (
        files.map((file) => <FileFacts key={file.id} file={file} />)
      )}
      {(choice === "favourite" || choice === "kept") && (
        <small>{text.lookalikes.chosenBy(photo.by)}</small>
      )}
      <div className="buttons">
        <ToggleButton
          label={favourite}
          name={buttonFor(favourite, number)}
          pressed={choice === "favourite"}
          busy={busy}
          onPress={props.onFavourite}
        />
        <ToggleButton
          label={keepToo}
          name={buttonFor(keepToo, number)}
          pressed={choice === "kept"}
          busy={busy}
          onPress={props.onKeep}
        />
      </div>
    </div>
  );
}

/** Some photos of the group, each with its buttons. */
function ChoiceGrid(props: {
  photos: LookalikePhoto[];
  numberOf: (photo: LookalikePhoto) => number;
  hasFavourite: boolean;
  busy: boolean;
  addressOf: (id: number) => To;
  list: string;
  onFavourite: (photo: LookalikePhoto) => void;
  onKeep: (photo: LookalikePhoto) => void;
  onFile: (photo: LookalikePhoto, file: number) => void;
}) {
  const { photos } = props;
  return (
    <PhotoGrid
      photos={photos}
      addressOf={props.addressOf}
      state={{ list: props.list }}
      below={(id) => {
        const photo = photos.find((one) => one.id === id);
        return (
          photo && (
            <PhotoChoice
              photo={photo}
              number={props.numberOf(photo)}
              isNew={props.hasFavourite && photo.choice === null}
              busy={props.busy}
              onFavourite={() => {
                props.onFavourite(photo);
              }}
              onKeep={() => {
                props.onKeep(photo);
              }}
              onFile={(file) => {
                props.onFile(photo, file);
              }}
            />
          )
        );
      }}
    />
  );
}

function OneGroup(props: { id: number; onLoggedOut: () => void }) {
  const { id, onLoggedOut } = props;
  const ask = useCallback(() => getLookalikeGroup(id), [id]);
  const { given, problem, look } = useAnswer(ask, onLoggedOut);
  const group = problem === "gone" ? undefined : given;
  const choosing = useChoosing(look, onLoggedOut);
  const { busy, change } = choosing;
  const [withKeys, setWithKeys] = useKeysSetting();
  const address = `/similar/${String(id)}`;
  const viewer = useViewer(address, `${address}/photos`);
  // Which groups the list showed. The browser keeps it with the page in its history.
  const { state } = useLocation() as { state: { list?: string } | null };
  const list = state?.list ?? "";

  const photos = group?.photos ?? [];
  const seen = photos.map((photo) => photo.id);
  const undecided = photos.filter((photo) => !isKept(photo));
  const kept = photos.filter(isKept);
  const favourites = undecided.filter(isFavourite);
  const numberOf = (photo: LookalikePhoto) => seen.indexOf(photo.id) + 1;

  // Keeping a photo moves it on the page. In the viewer, the order stays until it is closed.
  const [order, setOrder] = useState<number[]>();
  if (viewer.id === undefined && order) setOrder(undefined);
  if (viewer.id !== undefined && group && !order)
    setOrder([...undecided, ...kept].map((photo) => photo.id));
  const inOrder = order?.filter((one) => seen.includes(one));
  const place = inOrder?.indexOf(viewer.id ?? NaN) ?? -1;
  const beside = (way: 1 | -1) =>
    inOrder && (place < 0 ? null : (inOrder[place + way] ?? null));

  /** Where the keyboard goes if the button that was pressed has moved or disappeared. */
  const goOnAt = useRef<string[]>([]);
  useLayoutEffect(() => {
    const places = goOnAt.current;
    goOnAt.current = [];
    if (document.activeElement !== document.body) return;
    places
      .map((one) => document.getElementById(one))
      .find((element) => element !== null)
      ?.focus();
  }, [given]);
  function press(
    send: () => Promise<void>,
    says: string,
    ...goOn: (string | undefined)[]
  ) {
    // Safari does not focus a button that the mouse presses, and then nothing is lost.
    const hadFocus = document.activeElement?.closest(".lookalikes");
    if (!busy && hadFocus && viewer.id === undefined)
      goOnAt.current = [...goOn, OUTCOME].filter((one) => one !== undefined);
    void change(send, says);
  }

  function pressFavourite(photo: LookalikePhoto) {
    const { said } = text.lookalikes;
    // Of several favourites, pressing one makes it the only one.
    if (isFavourite(photo) && favourites.length === 1)
      press(() => forgetFavourite(photo.id), said.noFavourite);
    else
      press(
        () => chooseFavourite(photo.id, seen),
        said.favourite(numberOf(photo)),
        linkId(photo.id),
      );
  }

  function pressKeep(photo: LookalikePhoto) {
    const { said } = text.lookalikes;
    const keep = !isKept(photo);
    const around = keep ? undecided : kept;
    const index = around.indexOf(photo);
    const neighbour = around[index + 1] ?? around[index - 1];
    press(
      () => keepPhoto(photo.id, keep),
      (keep ? said.kept : said.notKept)(numberOf(photo)),
      neighbour && linkId(neighbour.id),
    );
  }

  function pressFile(photo: LookalikePhoto, file: number) {
    press(
      () => chooseFavourite(photo.id, seen, file),
      text.lookalikes.said.file,
    );
  }

  const isDone = !!group && group.state !== "open";
  const nextGroup = (linkName?: string) =>
    group?.next != null && (
      <Link
        id={linkName}
        className={isDone ? "button main" : "button"}
        to={`/similar/${String(group.next)}`}
        state={{ list }}
      >
        {text.lookalikes.nextGroup}
      </Link>
    );
  const previousGroup = group?.previous != null && (
    <Link
      className="button"
      to={`/similar/${String(group.previous)}`}
      state={{ list }}
    >
      {text.lookalikes.previousGroup}
    </Link>
  );
  const allGroups = (
    <Link className="button" to={`/similar${list}`}>
      {text.lookalikes.toGroups}
    </Link>
  );
  const [onlyFavourite] = favourites;
  const canConfirm =
    group?.state === "open" && favourites.length === 1 && onlyFavourite;
  const openPhoto = photos.find((photo) => photo.id === viewer.id);

  return (
    <Page title={text.lookalikes.groupTitle}>
      {problem === "gone" && (
        <>
          <p>{text.lookalikes.gone}</p>
          {allGroups}
        </>
      )}
      {problem === "failed" && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={() => void look()}>
            {text.tryAgain}
          </button>
        </>
      )}
      {!given && !problem && <p role="status">{text.loading}</p>}
      {group && (
        <div className="lookalikes one-group">
          <h2>
            {text.lookalikes.filesIn(
              photos.reduce((sum, { files }) => sum + files.length, 0),
              photos.length,
            )}
          </h2>
          <p role="status" id={OUTCOME} tabIndex={-1}>
            {describeState(group)}
            {isDone && group.next === null && (
              <> {text.lookalikes.nothingNext}</>
            )}
          </p>
          <p role="status" className="only-read">
            {choosing.said}
          </p>
          <div className="tools">
            {canConfirm && (
              <button
                type="button"
                className="main"
                aria-disabled={busy}
                onClick={() => {
                  press(
                    () =>
                      chooseFavourite(
                        canConfirm.id,
                        seen,
                        // The one with the tick on the screen.
                        canConfirm.files.length > 1
                          ? canConfirm.files.find((file) => file.stays)?.id
                          : undefined,
                      ),
                    text.lookalikes.said.favourite(numberOf(canConfirm)),
                    NEXT_GROUP,
                  );
                }}
              >
                {text.lookalikes.lookedAtAll}
              </button>
            )}
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => {
                const { said } = text.lookalikes;
                if (undecided.length > 0)
                  press(
                    () => keepAllPhotos(group.photo_id, seen, true),
                    said.allKept,
                  );
                else
                  press(
                    () => keepAllPhotos(group.photo_id, seen, false),
                    said.noneKept,
                  );
              }}
            >
              {undecided.length > 0
                ? text.lookalikes.keepAll
                : text.lookalikes.undoKeepAll}
            </button>
            {previousGroup}
            {nextGroup(NEXT_GROUP)}
            {allGroups}
            {choosing.problem && viewer.id === undefined && (
              <p className="problem" role="alert">
                {choosing.problem}
              </p>
            )}
          </div>
          <p>{text.lookalikes.openHint}</p>
          {undecided.length > 0 && (
            <ChoiceGrid
              photos={undecided}
              numberOf={numberOf}
              hasFavourite={favourites.length > 0}
              busy={busy}
              addressOf={viewer.addressOf}
              list={list}
              onFavourite={pressFavourite}
              onKeep={pressKeep}
              onFile={pressFile}
            />
          )}
          {kept.length > 0 && (
            <section>
              <h2>{text.lookalikes.keptPhotos}</h2>
              <ChoiceGrid
                photos={kept}
                numberOf={numberOf}
                hasFavourite={favourites.length > 0}
                busy={busy}
                addressOf={viewer.addressOf}
                list={list}
                onFavourite={pressFavourite}
                onKeep={pressKeep}
                onFile={pressFile}
              />
            </section>
          )}
          {/* Again, because a large group is long. */}
          <div className="buttons">
            {previousGroup}
            {nextGroup()}
          </div>
          <label className="choice for-keys">
            <input
              type="checkbox"
              checked={withKeys}
              onChange={(event) => {
                setWithKeys(event.target.checked);
              }}
            />
            {text.lookalikes.useKeys}
          </label>
        </div>
      )}
      {viewer.id !== undefined && problem !== "gone" && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
          previous={beside(-1)}
          next={beside(1)}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={onLoggedOut}
          faceActions={(face, onChange) => (
            <FaceLink face={face} onChange={onChange} />
          )}
          extra={
            openPhoto && {
              buttons: [
                {
                  label: text.lookalikes.favourite,
                  pressed: isFavourite(openPhoto),
                  letter: withKeys ? text.lookalikes.keys.favourite : undefined,
                  onPress: () => {
                    pressFavourite(openPhoto);
                  },
                },
                {
                  label: text.lookalikes.keepToo,
                  pressed: isKept(openPhoto),
                  letter: withKeys ? text.lookalikes.keys.keep : undefined,
                  onPress: () => {
                    pressKeep(openPhoto);
                  },
                },
              ],
              busy,
              keysHint: withKeys ? text.lookalikes.keysHint : undefined,
              says: choosing.said,
              problem: choosing.problem,
            }
          }
        />
      )}
    </Page>
  );
}
