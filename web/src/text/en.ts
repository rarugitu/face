import { type Kinds, kindsOf } from "./kinds";

const numberOf = (count: number) => count.toLocaleString("en");
const counted = (count: number, word: string) =>
  `${numberOf(count)} ${word}${count === 1 ? "" : "s"}`;
const listOf = (names: string[]) => new Intl.ListFormat("en").format(names);

const NAMES: Record<Kinds, string> = {
  photos: "photos",
  movies: "movies",
  both: "photos and movies",
};
/** Such as "2 photos and 1 movie". `movies` says how many of them are movies. */
function photosOf(count: number, movies = 0, nothing: Kinds = "photos") {
  if (count === 0) return `0 ${NAMES[nothing]}`;
  return listOf([
    ...(count > movies ? [counted(count - movies, "photo")] : []),
    ...(movies > 0 ? [counted(movies, "movie")] : []),
  ]);
}

const timeOf = (moment: string) =>
  new Date(moment).toLocaleString("en", {
    dateStyle: "medium",
    timeStyle: "short",
  });
const eitherOf = (names: string[]) =>
  new Intl.ListFormat("en", { type: "disjunction" }).format(names);

/** Who did something. The name is empty when that account was removed. */
interface Who {
  by: string | null;
  by_you: boolean;
}

const nameOf = ({ by, by_you }: Who) =>
  by_you ? "You" : (by ?? "Someone whose account was removed");
/** The same in the middle of a sentence. */
const doerOf = ({ by, by_you }: Who) =>
  by_you ? "you" : (by ?? "someone whose account was removed");

/** What a photo does not have, so that a search cannot judge it. */
interface Lack {
  date: "none" | null;
  place: "none" | "no_town" | null;
}

function lackOf({ date, place }: Lack): string {
  const things = [
    date && "date",
    place && { none: "location", no_town: "town nearby" }[place],
  ];
  return `no ${things.filter(Boolean).join(" or ")}`;
}

/** Every text a user can see. Components never contain text themselves. */
export const en = {
  appName: "Face",
  language: "Language",
  loading: "Loading…",
  close: "Close",
  cancel: "Cancel",
  skipToContent: "Skip to content",
  mainMenu: "Main menu",
  placeNamesFrom: "Place names: shortened list from",
  geoNames: "GeoNames",
  placeNamesLicence: "CC BY 4.0",
  softwareLicences: "Licences of the software in these pages",
  pageTitle: (page: string) => `${page} – Face`,

  serverProblem:
    "The app cannot be reached. Check that it is running, then try again.",
  tryAgain: "Try again",
  tooManyAttempts: (seconds: number) =>
    seconds < 60
      ? `Too many failed attempts. Try again in ${String(seconds)} seconds.`
      : `Too many failed attempts. Try again in ${String(Math.ceil(seconds / 60))} minutes.`,

  name: "Name",
  personName: "Name",
  password: "Password",
  newPassword: "New password",
  repeatPassword: "Repeat the password",
  passwordHint: "At least 10 characters.",
  passwordsDiffer: "The two passwords are not the same.",

  setupTitle: "Welcome to Face",
  setupIntroduction:
    "Create the owner account. Write the password down somewhere safe, because it cannot be recovered.",
  setupButton: "Create account",
  setupAlreadyDone:
    "There is already an owner account. Reload this page to log in.",
  setupRefused: "This name or password cannot be used. Try another one.",

  loginTitle: "Log in",
  loginButton: "Log in",
  loginRefused: "The name or password is wrong.",
  logOut: "Log out",

  changePassword: "Change password",
  currentPassword: "Current password",
  currentPasswordWrong: "The current password is wrong.",
  passwordChanged:
    "Your password was changed. Other browsers have been logged out.",

  loginWithIam: "Log in with a passkey",
  iamExplanation: (iam: string) =>
    `This opens ${iam}, where you log in with your passkey. Then you come back here.`,
  loginWithPassword: "Log in with a password",
  passwordExplanation: "Only the first account has a password.",
  lookWithoutLogin: "Look around without logging in",
  iamProblems: {
    failed: "Logging in did not work. Try again.",
    no_role:
      "You have no access to this library yet. Ask its owner to give you the role “family” for Face in the login service.",
    unavailable:
      "The login service cannot be reached at the moment. Try again later. The first account can still log in with its password.",
  } as Partial<Record<string, string>> & { failed: string },
  visitor: "Visitor",
  needsLogin: "Log in to use this page.",

  accounts: "Family accounts",
  accountsExplanation:
    "Everyone with an account sees the same photos, movies and people. Family members can search, add photos, and name or correct people. Only you can manage accounts and the photo folder, and delete photos that others have added.",
  accountList: (count: number) => `Accounts (${String(count)})`,
  accountStates: { owner: "Owner", family: "Family member" },
  addAccount: "Add a family member",
  addAccountSteps: (iam: string) => [
    `Invite them on ${iam}, if they have no passkey there yet.`,
    "Give them the role “family” for Face there.",
    "They log in here, and then appear in the list above.",
  ],
  noIam:
    "Family members log in through a login service, and none is set up yet. The README of Face explains how.",
  visitors: "Without a login",
  visitorsMayLook: "Everyone can look at the library without logging in",
  visitorsExplanation:
    "They see all photos, movies, names and places, can search, and can download the originals. They cannot change or add anything.",
  visitorsWarning:
    "This is for everyone who can open this address, such as every guest in your Wi-Fi. Logins are not needed any more to see your family’s photos and movies.",
  visitorsLetIn: "Everyone can look at the library now.",
  visitorsKeptOut: "Now only people with a login see the library.",
  accountGone: "This account was already removed.",
  removeAccount: "Remove account",
  removeAccountOf: (name: string) => `Remove account of ${name}`,
  removeAccountTitle: (name: string) => `Remove the account of ${name}?`,
  removeAccountExplanation: (name: string) => [
    `First take the role for Face away from ${name} in the login service. Otherwise ${name} can log in again, and gets a new account.`,
    `${name} is logged out everywhere. This cannot be undone.`,
    `Everything ${name} added stays: photos, names and answers. Face forgets who added it, and only shows “${nameOf({ by: null, by_you: false })}”.`,
    `Photos, movies and faces of ${name} stay too. To delete those, use the pages Photos and People. Backups you made before still hold the account.`,
  ],
  accountRemoved: (name: string) => `The account of ${name} was removed.`,
  helpScan: "Help with scanning",
  helpScanExplanation:
    "A faster computer of yours can help Face for a while, for example during the first scan. Start the command “make help-scan” there. It shows a code.",
  helpScanWarning:
    "The computer can then fetch all original photos that wait for scanning, and send back which faces are in them, for up to 24 hours. Only type a code that you see in your own command window right now. If someone else sent you one, do not type it.",
  helpCode: "Code from the command",
  helpAllow: "Allow this computer to help",
  helpAllowed: "This computer may help now. The command goes on by itself.",
  helpCodeWrong:
    "No command waits with this code. Codes end after 10 minutes, and the command then shows a new one.",
  helpNeedsIam:
    "You are logged in with the password. To allow a computer, log in with your passkey.",
  helpWithoutIam:
    "This only works with a login service, and none is set up yet. The README of Face explains how.",
  helpers: (count: number) => `Computers that may help now (${String(count)})`,
  noHelpers: "No computer may help at the moment.",
  helperTimes: (since: string, until: string) =>
    `Allowed on ${timeOf(since)}, ends on ${timeOf(until)} at the latest`,
  helperEnd: "End",
  helperEndOf: (since: string) => `End the help allowed on ${timeOf(since)}`,
  helperEnded: "This computer cannot fetch any more photos.",
  toHelpScan: "Let another computer help with scanning",
  onlyForOwner: "Only the owner of this library can use this page.",

  faceHistory: "History",
  faceHistoryTitle: "History of this face",
  faceIsNow: (person: { name: string | null } | null, confirmed: boolean) => {
    if (!person) return "This face does not belong to anyone at the moment.";
    if (!person.name) return "This face is in a group without a name.";
    return confirmed
      ? `This is ${person.name}. Someone confirmed it.`
      : `Face thinks that this is ${person.name}. Nobody has confirmed it.`;
  },
  noHistory: "Nobody has said anything about this face yet.",
  whatWasSaid: (who: Who, yes: string[], no: string[], notSure: string[]) => {
    const name = nameOf(who);
    if (yes.length > 0)
      return (
        `${name} said that this is ${listOf(yes)}` +
        (no.length > 0 ? `, and not ${eitherOf(no)}.` : ".")
      );
    if (no.length > 0) return `${name} said that this is not ${eitherOf(no)}.`;
    return `${name} ${who.by_you ? "were" : "was"} not sure whether this is ${eitherOf(notSure)}.`;
  },
  someoneWithoutName: "someone without a name",
  undoneBy: (who: Who, time: string) => `Undone by ${doerOf(who)}, ${time}`,
  newerCounts: "A newer answer counts instead.",
  undoWhat: (what: string) => `Undo: ${what}`,
  undoExplanation:
    "After undoing an answer, the one before it counts again. If there is none, Face decides by itself.",
  undoOnlyOwn:
    "You can undo your own answers. The owner can undo those of everyone.",
  historyGone:
    "This has changed in the meantime. Close the history and open it again.",

  photos: "Photos",
  noPhotos: "There are no photos yet. Add some below.",
  noPhotosForVisitors: "There are no photos yet.",
  scanning: "Scanning photos and movies",
  scanFinished: "Scan finished",
  scanned: (done: number, total: number) =>
    `Scanned: ${String(done)} of ${String(total)}.`,
  scanSpeed: (perMinute: number, waiting: number) => {
    const speed =
      perMinute < 1
        ? "Less than 1 photo a minute"
        : `About ${counted(Math.round(perMinute), "photo")} a minute`;
    const minutes = waiting / perMinute;
    const left =
      minutes < 1
        ? "less than a minute"
        : minutes < 90
          ? `about ${counted(Math.round(minutes), "minute")}`
          : `about ${counted(Math.round(minutes / 60), "hour")}`;
    return `${speed}, ${left} left.`;
  },
  moviesWaiting: (movies: number, afterPhotos: boolean) =>
    afterPhotos
      ? `Movies waiting: ${String(movies)}. They come after the photos.`
      : `Movies waiting: ${String(movies)}. A long one can take many minutes.`,
  found: (photos: number, faces: number, movies = 0) =>
    `Photos: ${String(photos - movies)}.` +
    (movies > 0 ? ` Movies: ${String(movies)}.` : "") +
    ` Faces found: ${String(faces)}.`,
  skippedPhotos: (count: number) => `Skipped: ${String(count)}.`,
  scannedPhotos: (kinds: Kinds = "photos") => `Scanned ${NAMES[kinds]}`,
  photoPages: "Pages",
  photoPage: (page: number, pages: number) =>
    `Page ${String(page)} of ${String(pages)}`,
  newerPhotos: "Newer",
  olderPhotos: "Older",
  addPhotos: "Add photos",
  addPhotosHint:
    "Or drop them anywhere on this page. JPEG, PNG, WebP and HEIC, up to 300 MB each.",
  addPhotosFromMac:
    "In the Photos app on a Mac, choose File > Export > Export Unmodified Originals, and add those files. Photos dragged straight from that app can be smaller copies with strange names.",
  uploading: (current: number, total: number) =>
    `Uploading ${String(current)} of ${String(total)}…`,
  uploaded: (added: number, known: number) =>
    [
      added > 0 || known === 0 ? `Uploaded: ${String(added)}.` : "",
      known > 0 ? `Already uploaded before: ${String(known)}.` : "",
    ]
      .filter(Boolean)
      .join(" "),
  notUploaded: (count: number) => `Not uploaded (${String(count)})`,
  uploadProblems: {
    413: "Too large",
    415: "Not a kind of photo that Face can read",
    422: "Damaged",
    503: "The disk for uploads cannot be reached. Try again later.",
    507: "There is no space left for more photos",
  } as Record<number, string>,
  uploadedPhotos: (count: number) => `Uploaded photos (${String(count)})`,
  onlyNewest: (count: number) => `Only the newest ${String(count)} are shown.`,
  deleteOnlyOwn:
    "You can delete photos that nobody else has uploaded. For the others, ask the owner.",
  scanStates: {
    waiting: "Waiting to be scanned",
    done: "Scanned",
    skipped: "Skipped",
  },
  skippedBecause: (reason: string) => `Skipped: ${reason}`,
  delete: "Delete",
  deletePhoto: (name: string) => `Delete ${name}`,
  deleteTitle: "Delete this photo?",
  deleteExplanation: (name: string) =>
    `This deletes ${name} from Face, with its faces and the names you gave them. This cannot be undone.`,
  deleted: (name: string) => `${name} was deleted.`,
  photoFrom: (date: string) => `Photo from ${date}`,
  photoWithoutDate: "Photo without a date",
  movieFrom: (date: string) => `Movie from ${date}`,
  movieWithoutDate: "Movie without a date",
  /** For screen readers, which would read 1:05 as a time of day. */
  withLength: (movie: string, seconds: number) => {
    const parts = [
      [Math.floor(seconds / 3600), "hour"],
      [Math.floor(seconds / 60) % 60, "minute"],
      [seconds % 60, "second"],
    ] as const;
    const some = parts.filter(([count]) => count > 0);
    return `${movie}, ${listOf(some.map(([count, word]) => counted(count, word)))} long`;
  },

  previousPhoto: "Previous",
  nextPhoto: "Next",
  outlineFaces: "Outline faces",
  fullSize: "Full size",
  download: "Download",
  viewerKeys: "Keys: ← and → for other photos, Esc to close.",
  fullSizeKeys:
    "Look around with the arrow keys or by dragging. Esc shows the whole photo again.",
  viewerFingers:
    "Swipe for other photos. Move two fingers apart on the photo to look closer.",
  fullSizeFingers:
    "Look around with one finger, and zoom with two. The Full size button shows the whole photo again.",
  play: "Play",
  playFrom: (time: string) => `Play from ${time}`,
  movieKeys:
    "Keys: ← and → for other photos and movies, Esc to close. In the player, the arrow keys can jump in the movie.",
  movieFingers:
    "Swipe on the picture for other photos and movies. The bottom of the player belongs to its own buttons.",
  cannotBePlayed:
    "This browser cannot play this movie. You can look at the pictures of its moments, or download it and open it in another app.",
  movieStopped:
    "The movie could not be loaded any further. Press Play to try again.",
  movieProblems: {
    folder_off:
      "The movie cannot be played now, because the disk that holds it cannot be reached. Check that the disk or NAS is connected and turned on, then press Play again. You can still look at the pictures of its moments.",
    no_access:
      "The movie cannot be played, because Face is not allowed to open it. You can still look at the pictures of its moments.",
    changed:
      "The movie cannot be played, because its file was changed. Look for new photos and movies in the photo folder. You can still look at the pictures of its moments.",
    gone: "The movie cannot be played, because its file was moved or deleted. You can still look at the pictures of its moments.",
  },
  inMovie: "Who is in it, and when",
  noFacesInMovie: "No faces were found in this movie.",
  inYourSearch: "In your search",
  playMoment: (name: string, times: string) => `Play ${times}, ${name}`,
  picture: "Picture",
  pictureOfMoment: (name: string, times: string) =>
    `Picture of ${name}, ${times}`,
  stillOf: (name: string, time: string) => `${name} at ${time}`,
  movieLength: "Length",
  photoArea: "Photo in full size",
  loadingFullSize: "Loading the full size…",
  photoAndFaces: (photo: string, names: string[], unnamed: number) => {
    const others =
      unnamed > 0
        ? [
            unnamed === 1
              ? "1 face without a name"
              : `${String(unnamed)} faces without a name`,
          ]
        : [];
    const all = new Intl.ListFormat("en").format([...names, ...others]);
    return all ? `${photo}, with ${all}` : photo;
  },
  photoDetails: "Details",
  photoDate: "Date",
  withoutDate: "No date",
  place: "Place",
  near: (places: string[]) => `Near ${places.join(", ")}`,
  noTownNearby: "No town nearby",
  noLocation: "No location",
  showOnMap: "Show on the map",
  file: "File",
  files: "Files",
  inFolder: (folder: string) => `Folder: ${folder}`,
  inTopFolder: "Directly in the photo folder",
  inUploads: "Uploaded",
  fileMissing: "Missing from the folder",
  noFile: (kind: "photo" | "movie") => `No file holds this ${kind} any more.`,
  moreCopies: (count: number) =>
    count === 1 ? "1 more copy" : `${numberOf(count)} more copies`,
  copies: "Copies",
  shownOnce: (count: number) =>
    `Face shows this picture once. There ${count === 1 ? "is 1 other copy" : `are ${numberOf(count)} other copies`}.`,
  hiddenCopy:
    "This is a copy. Lists leave it out, because Face shows each picture once.",
  copyInLists: "This one is in the lists.",
  openCopy: (what: string) => `Look at this copy: ${what}`,
  notTheSame: "Not the same picture",
  notTheSameAs: (what: string) => `Not the same picture: ${what}`,
  notTheSameExplanation:
    "If a copy is really another picture, say so. Face then shows both, and never joins them again.",
  shownBoth: "Face now shows both pictures.",
  differentPictures: "Not the same picture",
  saidDifferent: (who: Who, time: string) =>
    `${nameOf(who)} said that this is another picture, ${time}`,
  openOther: "Look at the other picture",
  differentUndone:
    "Undone. If Face still finds that they are the same picture, it shows them once.",
  copiesChanged: "This has changed in the meantime.",
  photoSize: "Size",
  pixels: (width: number, height: number) =>
    `${String(width)} × ${String(height)} pixels`,
  faces: (count: number) => `Faces (${String(count)})`,
  noFaces: "No faces were found in this photo.",
  aboutPerson: (name: string) => `About ${name}`,
  nameThisFace: "Who is this?",
  sameGroup: "Same person",
  unnamedFace: (number: number) => `Face ${String(number)}, without a name`,
  unknownPhoto: "This photo is not in your library. It may have been removed.",
  originalProblems: {
    folder_off:
      "The original is not available, because the disk that holds it cannot be reached. Check that the disk or NAS is connected and turned on. You can still see the smaller preview.",
    no_access:
      "The original is not available, because Face is not allowed to open it. You can still see the smaller preview.",
    changed:
      "The original is not available, because its file was changed. Look for new photos in the photo folder. You can still see the smaller preview.",
    gone: "The original is not available, because its file was moved or deleted. You can still see the smaller preview.",
  },
  cannotBeShown:
    "The full size cannot be shown. You can still download the original.",

  search: "Search",
  searchButton: "Search",
  changeSearch: "Change the search",
  searchedFor: (conditions: string[], kinds: Kinds = "photos") => {
    const what = NAMES[kinds].replace(/^./, (letter) => letter.toUpperCase());
    return `${what} ${listOf(conditions)}`.trim();
  },
  newSearch: "Start a new search",
  choicesProblem:
    "The people, dates and places to choose from could not be loaded.",
  notSearchedYet: "Press Search to see the results of these changes.",
  photosOrMovies: "Photos or movies",
  showKinds: {
    "": "Photos and movies",
    photo: "Only photos",
    movie: "Only movies",
  },
  peopleInPhoto: (kinds: Kinds = "photos") =>
    `People in the ${{ photos: "photo", movies: "movie", both: "photo or movie" }[kinds]}`,
  peopleNotInPhoto: (kinds: Kinds = "photos") =>
    `People not in the ${{ photos: "photo", movies: "movie", both: "photo or movie" }[kinds]}`,
  chosenPeople: (label: string, names: string[]) =>
    `${label}: ${names.length > 0 ? listOf(names) : "none chosen"}`,
  allOfThem: "Each result shows all of the people you choose.",
  noneOfThem: "No result shows any of the people you choose.",
  findPerson: "Find by name",
  findPersonHint: "When only one name is left, press Enter to choose it.",
  openPersonHint: "When only one name is left, press Enter to open it.",
  peopleFound: (count: number) =>
    count === 1 ? "1 name found." : `${numberOf(count)} names found.`,
  personChosen: (name: string) => `${name} was chosen.`,
  withPhotos: (name: string, photos: number) => `${name} (${numberOf(photos)})`,
  nobodyNamed:
    "Nobody has a name yet. Once people have names, you can search for them here.",
  personWithoutName: "Someone without a name",
  personNotListed: "Someone who is not in the list",
  dateTaken: "Date taken",
  firstDay: "From",
  lastDay: "To",
  photoDates: (first: string, last: string, kinds: Kinds = "photos") =>
    `Your ${NAMES[kinds]} are from ${first} to ${last}.`,
  noDate: (photos: number) => `No date (${numberOf(photos)})`,
  placeTaken: "Place",
  country: "Country",
  anyCountry: "Anywhere",
  town: "Town",
  anyTown: "Any town",
  townNotListed: "A town that is not in the list",
  noTown: {
    none: (photos: number) => `No location (${numberOf(photos)})`,
    no_town: (photos: number) => `No town nearby (${numberOf(photos)})`,
  },
  /** `nothing` is what the search was for, in case that there is nothing. */
  photosFound: (count: number, movies = 0, nothing: Kinds = "photos") =>
    photosOf(count, movies, nothing),
  firstPage: "First page",
  leftOut: (count: number, lack: Lack, movies = 0) => {
    const kinds = kindsOf(count, movies);
    if (count === 1)
      return `1 more ${kinds === "movies" ? "movie" : "photo"} fits, but has ${lackOf(lack)}.`;
    return `${numberOf(count)} more ${NAMES[kinds]} fit, but have ${lackOf(lack)}.`;
  },
  showLeftOut: (lack: Lack, kinds: Kinds = "photos") =>
    `Show ${NAMES[kinds]} with ${lackOf(lack)}`,
  nothingFound: (kinds: Kinds = "photos") =>
    `No ${kinds === "both" ? "photos or movies" : NAMES[kinds]} fit this search.`,
  libraryEmpty: "There are no photos in your library yet.",
  pageEmpty: "There is nothing on this page any more.",
  removeOne: "You can remove a condition:",
  removeCondition: (
    condition: string,
    photos?: number,
    movies = 0,
    nothing: Kinds = "photos",
  ) =>
    `Remove “${condition}”` +
    (photos === undefined ? "" : `: ${photosOf(photos, movies, nothing)}`),
  removeSeveral:
    "Removing one condition is not enough. Remove several, or start a new search.",
  conditions: {
    with: (name: string) => `with ${name}`,
    without: (name: string) => `without ${name}`,
    from: (day: string) => `from ${day}`,
    to: (day: string) => `until ${day}`,
    days: (first: string, last: string) => `from ${first} to ${last}`,
    place: (name: string) => `in ${name}`,
    kind: { photo: "only photos", movie: "only movies" },
    noDate: "no date",
    noTown: { none: "no location", no_town: "no town nearby" },
  },
  thisTown: "this town",
  townHasNoPhotos:
    "Nothing in your library is from the town in this search any more.",
  peopleGone: (count: number) =>
    count === 1
      ? "One of the people in this search is no longer in your library. They may have been deleted, or merged with someone else."
      : `${numberOf(count)} of the people in this search are no longer in your library. They may have been deleted, or merged with others.`,
  searchWithoutThem: "Search without them",
  townGone: "The town in this search is no longer in the list of towns.",
  searchWithoutTown: "Search without the town",
  withAndWithout: (names: string[]) =>
    `This search is for ${listOf(names)}, and also without ${listOf(names)}. Nothing can be both.`,
  onlyWith: (names: string[]) => `Search with ${listOf(names)}`,
  onlyWithout: (names: string[]) => `Search without ${listOf(names)}`,
  datesReversed: "The first day of this search is after the last day.",
  swapDates: "Swap the two days",
  dateAndNoDate:
    "This search is for certain days, and also for no date. Nothing can be both.",
  onlyDates: "Search by the days",
  onlyNoDate: "Search for no date",
  placeAndNoPlace:
    "This search is for a certain place, and also for no place. Nothing can be both.",
  onlyPlace: "Search by the place",
  onlyNoPlace: "Search for no place",
  wrongPage: "This page of the search does not exist.",
  tooManyPeople: "This search has too many people. Choose at most 50.",
  notUnderstood: (parts: string[]) =>
    `Face does not understand this part of the web address: ${listOf(parts)}.`,
  searchWithoutPart: "Search without that part",

  location: "Location",
  map: (kinds: Kinds = "photos") => `Map of your ${NAMES[kinds]}`,
  mapKeys:
    "Drag to move the map, and use the wheel to zoom. With the keyboard, choose the map, then use the arrow keys, + and −.",
  mapFingers:
    "Move the map with one finger, and zoom with two. Touch a circle to see what is there.",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  showAllOnMap: "Show everything",
  skipMap: "Skip the map",
  numberOnMap: (photos: number) => numberOf(photos),
  photosHere: (photos: number, movies = 0) =>
    `${photosOf(photos, movies)} on this part of the map`,
  photosNear: (photos: number, town: string | null, movies = 0) =>
    town
      ? `${photosOf(photos, movies)} near ${town}`
      : `${photosOf(photos, movies)}, no town nearby`,
  photosIn: (photos: number, place: string, movies = 0) =>
    place
      ? `${photosOf(photos, movies)} in ${place}`
      : photosOf(photos, movies),
  placeIsEmpty: "There is nothing here any more.",
  noPhotosOnMap: (kinds: Kinds = "photos") =>
    `None of your ${NAMES[kinds]} say where they were taken, so the map is empty. Many phones save the place, if they are allowed to.`,
  notOnMap: (photos: number, movies = 0) =>
    photosOf(photos, movies) +
    (photos === 1
      ? " has no location, so it is not on the map."
      : " have no location, so they are not on the map."),
  showNotOnMap: (kinds: Kinds = "photos") =>
    `Show ${NAMES[kinds]} with no location`,
  countriesAndTowns: "Countries and towns",
  townsIn: (country: string, towns: number) =>
    `Towns in ${country} (${numberOf(towns)})`,
  outlinesFrom: "Coastlines, lakes and borders:",
  naturalEarth: "Natural Earth",

  findSimilar: "Find similar faces",
  similarFaces: "Similar faces",
  exampleFace: "The face you are searching with",
  photoOfExample: "Photo with this face",
  movieOfExample: (time: string) => `Movie with this face, from ${time}`,
  similarFound: (count: number, movies = 0) =>
    count === 0
      ? "No similar faces found"
      : `${photosOf(count, movies)} with similar faces`,
  similarFoundFor: (face: string, found: string) => `${face}: ${found}`,
  onlySimilar:
    "The most similar faces come first. They look alike, but they are not always the same person. The further down, the less certain it is.",
  nothingSimilar:
    "No face in your library looks enough like this one. A photo that shows the face larger, sharper or from the front may find more.",
  ruledOut: (count: number, movies = 0) =>
    photosOf(count, movies) +
    (count === 1
      ? " is left out, because someone said that it shows a different person."
      : " are left out, because someone said that they show a different person."),
  whoIsExample: (name: string | null | undefined, confirmed: boolean) => {
    if (!name) return "Nobody has named this face yet.";
    return confirmed ? `This is ${name}.` : `Face thinks that this is ${name}.`;
  },
  thisIs: (name: string) => `This is ${name}`,
  someoneElseIs: "Or is it someone else?",
  alsoChosen: (count: number) => `Other faces chosen: ${String(count)}`,
  chooseSimilar:
    "Tick the faces that show the same person, then say above who it is. They are all saved together.",
  sameAsExample: "Same person",
  similarFace: (name: string | undefined, photo: string) =>
    name ? `${name}, ${photo}` : photo,
  similarProblems: {
    unknown_face:
      "This face is no longer in your library. Its photo or movie may have been removed.",
    face_not_ready:
      "Face has not finished with this photo yet. Try again when the scan is done.",
    other_model:
      "Face was updated in the meantime. Please choose the photo again.",
    wrong_page: "This page of the search does not exist.",
  } as Record<string, string>,
  similarRefused: "Face cannot search with this face.",
  searchWithPhoto: "Search with a photo",
  exampleIntroduction:
    "Choose a photo of someone to find photos and movies with a similar face. The photo is only used for this search. Face forgets it when you leave or reload this page, unless you add it to the library.",
  chooseExample: "Choose a photo",
  chooseExampleHint:
    "Or drop one anywhere on this page. JPEG, PNG, WebP or HEIC, up to 300 MB.",
  lookingForFaces: "Looking for faces…",
  examplePhoto: "The photo you chose",
  /** A guess of the software. The number tells two faces with the same name apart. It comes first,
   * because outlines cut off the end of long names. */
  probably: (name: string, number?: number) =>
    number === undefined
      ? `Probably ${name}`
      : `Face ${String(number)}, probably ${name}`,
  facesInExample: (count: number, name?: string) => {
    if (count === 0)
      return "No face was found in this photo. Try one that shows the face larger or from the front.";
    if (count === 1 && name) return `1 face was found. It is probably ${name}.`;
    return count === 1
      ? "1 face was found."
      : `${numberOf(count)} faces were found. Choose the one to search for.`;
  },
  chooseFace: "Faces in the photo you chose",
  exampleProblems: {
    413: "This photo is too large. It can have up to 300 MB and 200 megapixels.",
    415: "This is not a kind of photo that Face can read. Choose a JPEG, PNG, WebP or HEIC file.",
    422: "This photo is damaged and cannot be read.",
    503: "Looking for faces in this photo failed. If it is a very large photo, try a smaller copy.",
  } as Record<number, string>,
  exampleNotKept: "Face has not added this photo to your library.",
  addExample: "Add this photo to the library",
  exampleStates: {
    busy: "Adding the photo…",
    added: "The photo was added to your library, and will be scanned soon.",
    known: "This photo was uploaded before, so it is in your library already.",
  },

  storage: "Storage",
  nightlyBackup: "Daily backup",
  noNightlyBackup:
    "There are no daily backups on this installation. The README says how to make a backup yourself.",
  backupExplanation:
    "Every day, Face saves its database on your NAS: names, answers, faces and accounts. Your photos and movies are not in it.",
  backupWarnings: {
    failed: "The last daily backup failed.",
    old: "There was no daily backup for more than a day.",
    never: "There is no daily backup yet.",
  },
  backupProblems: {
    folder:
      "The folder for backups cannot be used. Check that the NAS is turned on and connected.",
    "no space": "There is not enough free space.",
    damaged:
      "What arrived on the NAS was damaged. Check the disks of the NAS and its network cable.",
    failed: "The log of the backup says more.",
  },
  lastBackup: (time: string) => `Last good backup: ${time}.`,
  noGoodBackup: "There is no good backup yet.",
  backupSize: (size: string) => `Its size is ${size}.`,
  aboutBackup: "More about the backup",
  spaceUsed: "Space used",
  spaceOf: {
    folder: "Photos in the folder",
    uploads: "Uploads",
    previews: "Previews",
    database: "Database",
  },
  spaceNotCounted: "Not counted yet",
  size: (bytes: number) => {
    if (bytes >= 999_500_000) return `${(bytes / 1e9).toFixed(1)} GB`;
    if (bytes >= 1_000_000) return `${String(Math.round(bytes / 1e6))} MB`;
    return bytes ? "Less than 1 MB" : "Nothing";
  },

  folder: "Photo folder",
  folderNotConnected:
    "No photo folder is connected. Set FACE_PHOTO_FOLDER in the file deploy/.env to the full path of a folder, then start the app again.",
  foldersNotConnected:
    "No photo folder is connected. The file docs/PI.md explains how to connect the folders of your NAS.",
  folderChecking: "Looking through the folder…",
  foldersChecking: "Looking through the folders…",
  folderNeverChecked: "The folder has not been checked yet.",
  folderChecked: (time: string) => `Last checked: ${time}`,
  folderProblems: {
    unavailable:
      "The folder is not available. Check that its disk or NAS is connected and turned on. Nothing in your library was changed.",
    empty:
      "The folder looks empty, although it held something before. Check that its disk or NAS is connected. Nothing in your library was changed.",
  },
  // For one of several folders, next to its name
  oneFolderProblems: {
    unavailable:
      "Not available. Check that the NAS is on, and that Face may still read this folder. Nothing in your library was changed.",
    empty:
      "This folder looks empty now, although it held something before. Check it on the NAS. Nothing in your library was changed.",
    alwaysEmpty:
      "Nothing here yet. If there should be something, check that the folder is connected.",
  },
  problemFolders: (names: string[]) =>
    names.length === 1
      ? `Some files have to wait, because this folder is not available: ${names.join("")}. The others are scanned meanwhile.`
      : `Some files have to wait, because these folders are not available: ${names.join(", ")}. The others are scanned meanwhile.`,
  oneFolderChecking: "Looking through it…",
  oneFolderFiles: (files: number, waiting: number, movies = 0) =>
    `Photos: ${String(files - movies)}.` +
    (movies ? ` Movies: ${String(movies)}.` : "") +
    (waiting ? ` Waiting to be scanned: ${String(waiting)}.` : ""),
  allFolders: "Your photo folders",
  oldFolders: "No longer connected",
  oldFoldersExplanation:
    "You have disconnected these folders. Their photos and movies stay in your library until you remove them here. If you connect a folder again under the same name, Face goes on with it.",
  onlyHere: (photos: number, movies = 0) =>
    photos === 0
      ? "Everything in it is also somewhere else in your library."
      : `Only in this folder: ${photosOf(photos, movies)}.`,
  removeFolder: (name: string) => `Remove ${name}`,
  removeFolderTitle: (name: string) => `Remove “${name}” from your library?`,
  removeFolderExplanation: (photos: number, movies = 0) =>
    photos === 0
      ? "Nothing leaves your library, because all of it is also somewhere else. No files are deleted."
      : photos === 1
        ? `This removes ${photosOf(1, movies)} from your library, with its faces and the names you gave them. This cannot be undone. No file is deleted.`
        : `This removes ${photosOf(photos, movies)} from your library, with their faces and the names you gave them. This cannot be undone. No files are deleted. It can take a few minutes.`,
  folderIsBack: "This folder is connected again, so nothing was removed.",
  folderFiles: (files: number, waiting: number, movies = 0) =>
    `In the folder: ${photosOf(files, movies)}.` +
    (waiting ? ` Waiting to be scanned: ${String(waiting)}.` : ""),
  checkFolder: "Look for new photos and movies",
  gonePhotos: (count: number, movies = 0) =>
    `Missing ${NAMES[kindsOf(count, movies)]} (${String(count)})`,
  goneExplanation:
    "They are no longer in the folder, but stay in your library until you remove them. If you put a file back, it is recognised again.",
  goneWait:
    "Face is still looking through the folders. A file can have moved to one that comes later, so you can only remove something after that.",
  goneMaybeMoved:
    "Not all folders are available now. If you moved files to one of those, wait until it is back. Otherwise you lose the names of the people in them.",
  goneReplaced: "A file that was replaced by a different one",
  remove: "Remove",
  removePhoto: (path: string) => `Remove ${path}`,
  removeAll: "Remove all in this list",
  removeTitle: "Remove from your library?",
  removeExplanation: (count: number, movies = 0) =>
    count === 1
      ? `This removes ${photosOf(1, movies)} from your library, with its faces and the names you gave them. This cannot be undone. No file is deleted.`
      : `This removes ${photosOf(count, movies)} from your library, with their faces and the names you gave them. This cannot be undone. No files are deleted.`,
  /** The server only says how many of them it has removed. */
  removed: (count: number, kinds: Kinds = "photos") => {
    if (kinds === "both")
      return `Removed from your library: ${numberOf(count)}.`;
    const what = photosOf(count, kinds === "movies" ? count : 0, kinds);
    return `${what} ${count === 1 ? "was" : "were"} removed.`;
  },
  skippedFiles: (count: number) => `Skipped files (${String(count)})`,
  onlyFirst: (count: number) => `Only the first ${String(count)} are shown.`,
  skipReasons: {
    unsupported: "Not a kind of photo or movie that Face can read",
    damaged: "Damaged",
    "too large": "Too large",
    "no access": "Face is not allowed to open it",
    failed: "Scanning it failed several times",
  } as Record<string, string>,
  skippedForUnknownReason: "Could not be read",

  people: "People",
  photoCount: (count: number, movies = 0) => photosOf(count, movies),
  peopleBeforePhotos:
    "There are no photos yet. Once you add some, Face looks for people in them.",
  peopleDuringScan:
    "Face is still looking for people. They appear here by themselves.",
  noPeople:
    "There is nobody to show yet. People appear here once Face has found the same face at least twice.",
  groups: (count: number) => `Who is this? (${String(count)})`,
  groupsHint:
    "Each group holds faces that look alike. Type a name and press Enter to go on to the next group. If someone has several groups, give them all the same name.",
  groupsForVisitors: (count: number) => `Without a name (${String(count)})`,
  noGroups: "All groups have a name or are hidden.",
  updateList: "Update the list",
  moreGroups: "Show more groups",
  whoIsGroup: (number: number) => `Group ${String(number)}: who is this?`,
  facesOfGroup: (number: number) => `See the faces of group ${String(number)}`,
  groupNumber: (number: number) => `Group ${String(number)}`,
  chooseGroup: (number: number) => `Choose group ${String(number)}`,
  chooseAll: "Choose all",
  chooseNone: "Choose none",
  hideChosen: (count: number) => `Hide the chosen groups (${String(count)})`,
  groupGone: "This group has changed. Update the list to see where it went.",
  saveName: "Save",
  knownPeople: "People with this name",
  named: (name: string) => `Saved as ${name}.`,
  hiddenNow: "Hidden",
  groupsHidden: (count: number) =>
    count === 1
      ? "1 group was hidden."
      : `${String(count)} groups were hidden.`,
  hiddenPeople: (count: number) => `Hidden (${String(count)})`,
  groupWithoutName: "Group without a name",
  showAgain: "Show again",
  showAgainWho: (who: string) => `Show again: ${who}`,
  changedMeanwhile:
    "This was not saved, because something here has changed in the meantime. Please look again.",
  nameRefused: "This name cannot be used. Try another one.",
  groupCannotBeEmpty:
    "You cannot take all faces out of a group. Hide the group instead, or move the faces to someone.",

  sameNameTitle: (name: string) => `Is this the same ${name}?`,
  sameNameExplanation: (name: string) =>
    `There is already someone called ${name}.`,
  mergeWarning:
    "If this is the same person, all their faces are put together. This cannot be undone.",
  samePerson: "Yes, the same person",
  samePersonWith: (photos: string) => `Same person as the one with ${photos}`,
  otherPerson: (name: string) => `No, someone else called ${name}`,
  faceOf: (name: string) => `A face of ${name}`,
  isHidden: "hidden",

  person: "Person",
  personGone: "This person is no longer here",
  personGoneExplanation:
    "The person was deleted or merged with someone else, or the group has changed. No photos or movies were deleted.",
  toPeople: "Go to all people",
  personHidden: "Hidden from the list of people.",
  whoIsThis: "Who is this?",
  rename: "Rename",
  renameTitle: (name: string) => `Rename ${name}`,
  merge: "Merge with someone",
  mergeTitle: (name: string) => `Who is the same person as ${name}?`,
  mergeHint: (name: string) =>
    `Their faces are put together under the name ${name}. You are asked once more before that happens.`,
  mergeSure: (name: string, other: string) =>
    `Are ${name} and ${other} the same person?`,
  mergeExplanation: (name: string) =>
    `All their faces are put together under the name ${name}. This cannot be undone.`,
  merged: (name: string) => `The faces were put together under ${name}.`,
  next: "Next",
  nobodyWithThatName: "Nobody else has this name.",
  hide: "Hide",
  personWasHidden: "Hidden. You can find hidden people on the People page.",
  personIsShown: "Shown in the list of people again.",
  deletePerson: "Delete person",
  deletePersonTitle: (name: string) => `Delete ${name}?`,
  deletePersonExplanation: (name: string) =>
    `Face forgets ${name}, and every answer about them. All photos and movies stay, and the faces can appear in a group without a name again. This cannot be undone.`,
  personDeleted: (name: string) =>
    `${name} was deleted. All photos and movies are still there.`,
  facesHint:
    "Choose the faces that are wrong, or confirm the ones that are right. To change the main picture, choose one face.",
  noFacesOfPerson: "No faces belong to this person at the moment.",
  faceNumber: (number: number) => `Face ${String(number)}`,
  photoOfFace: (number: number) => `Photo of face ${String(number)}`,
  photoOf: "Photo",
  /** From when on the face can be seen, such as 0:12. */
  movieAt: (time: string) => `Movie, from ${time}`,
  movieOfFace: (number: number, time: string) =>
    `Movie, from ${time}, with face ${String(number)}`,
  fromTime: (time: string) => `from ${time}`,
  allPhotosOf: (name: string, kinds: Kinds = "photos") =>
    `All ${NAMES[kinds]} of ${name}`,
  allPhotosOfGroup: (kinds: Kinds = "photos") =>
    `All ${NAMES[kinds]} of this group`,
  timeTravel: "Time travel",
  timeTravelOf: (name: string) => `Time travel: ${name}`,
  timeOrder: "Time order",
  newestFirst: "Newest first",
  oldestFirst: "Oldest first",
  timeTravelNewest:
    "From the newest to the oldest. Photos and movies without a date are at the end.",
  timeTravelOldest:
    "From the oldest to the newest. Photos and movies without a date are at the end.",
  backToPerson: "Back to this person",
  noPhotosInTime: "There are no photos or movies here yet.",
  confirmed: "✓ Confirmed",
  chosenFaces: (count: number) => `Chosen: ${String(count)}`,
  chooseAllFaces: "Choose all on this page",
  confirmFaces: "Confirm",
  mainPicture: "Main picture",
  isMainPicture: "★ Main picture",
  mainPictureChosen: "This main picture was chosen by a person.",
  mainPictureAutomatic: "This main picture was picked automatically.",
  useAsMainPicture: "Use as main picture",
  mainPictureChanged: "This is the main picture now. The face is confirmed.",
  pickAutomatically: "Pick one automatically",
  mainPicturePicked: "The main picture is picked automatically again.",
  moveFaces: "Move to someone else",
  takeFacesAway: (name: string) => `Not ${name}`,
  takeOutOfGroup: "Take out of this group",
  moveTitle: "Who are the chosen faces?",
  move: "Move",
  facesConfirmed: (count: number) => `Confirmed: ${String(count)}.`,
  facesMoved: (count: number, name: string) =>
    `Moved to ${name}: ${String(count)}.`,
  facesTakenAway: (count: number) => `Taken away: ${String(count)}.`,
  undone: "Undone. A face without a name can take a moment to appear again.",
  cannotUndo:
    "This cannot be undone any more, because something here has changed since.",
  facePages: "Pages of faces",
  newerFaces: "Newer faces",
  olderFaces: "Older faces",

  questions: "Questions",
  questionsLink: (open: number) =>
    open > 0 ? `Questions (${String(open)})` : "Questions",
  isThis: (name: string) => `Is this ${name}?`,
  askedFace: "The face in question",
  confirmedFaces: (name: string) => `Confirmed faces of ${name}`,
  confirmedFace: (name: string, number: number) =>
    `${name}, confirmed face ${String(number)}`,
  answers: { yes: "Yes", no: "No", "not sure": "Not sure" },
  undo: "Undo",
  /** Single letters that people can press. Each must be a different one. */
  keys: {
    yes: "Y",
    no: "N",
    "not sure": "S",
    someoneElse: "E",
    wholePhoto: "P",
    undo: "U",
  },
  wholePhoto: "Show the whole photo",
  /** On the outline of the face in question. */
  maybe: (name: string) => `${name}?`,
  someoneElse: "Someone else",
  someoneElseHint:
    "Start typing to find someone you know. A name that is not there yet adds a new person.",
  someoneElseSimilar: "Find similar faces first",
  noFaceToSee:
    "Only the back of a head, or no face to see? Answer “No” if it is the wrong person, and “Not sure” if it is the right one. Confirming such a picture can lead to wrong suggestions.",
  useKeys: "Answer by pressing a single key",
  yourAnswer: {
    yes: "Your last answer: yes.",
    no: "Your last answer: no.",
    "not sure": "Your last answer: not sure.",
  },
  yourAnswerWas: (name: string) => `Your last answer: ${name}.`,
  answerUndone: "Your last answer was undone.",
  questionClosed: "The question before this one is no longer open.",
  openQuestions: (count: number) => `Open questions: ${String(count)}`,
  noQuestions:
    "There is nothing to ask right now. When Face finds a face that it is not sure about, the question appears here.",
  answersNotSaved:
    "Your last answer could not be saved. Check that the app is running, then answer again.",
  faceGone: "That face or person is no longer in your library.",

  /** Groups of photos that look alike, and the report about them. */
  lookalikes: {
    tab: "Similar",
    title: "Similar photos",
    explanation:
      "Each group holds photos that look alike, or the same photo stored several times. Choose the favourite in each, and the report lists the other files for you. Face never deletes any.",
    whichGroups: "Which groups",
    show: {
      open: (groups: number) => `To decide (${numberOf(groups)})`,
      decided: (groups: number) => `Decided (${numberOf(groups)})`,
      kept: (groups: number) => `Everything kept (${numberOf(groups)})`,
    },
    left: (photos: number) =>
      `Face is still comparing ${counted(photos, "photo")}. More groups may follow.`,
    nothingFound: "No similar photos were found.",
    nothing: {
      open: "There is nothing left to decide.",
      decided: "No group has a favourite yet.",
      kept: "There is no group in which everything is kept.",
    },
    filesIn: (files: number, photos: number) =>
      `${counted(files, "file")}, ${counted(photos, "photo")}`,
    previousPage: "Previous page",
    nextPage: "Next page",
    toReport: (groups: number) => `Report (${counted(groups, "group")})`,

    groupTitle: "Group of similar photos",
    gone: "These photos are not a group any more. The group has changed, or files were moved or deleted.",
    toGroups: "All groups",
    previousGroup: "Previous group",
    nextGroup: "Next group",
    nothingNext: "There is no other group to decide.",
    states: {
      open: "Choose the best photo as the favourite. You can also keep others.",
      newPhotos:
        "Some photos joined this group or came back to it after the favourite was chosen. Look at them, then confirm the favourite or choose another one.",
      newFiles:
        "The favourite is now stored in more places than when it was chosen. Choose which file stays, or confirm the one that is ticked now.",
      fileGone:
        "The file of the favourite that was chosen to stay is gone. Choose another file, or confirm the one that is ticked now.",
      severalFavourites:
        "Two groups have become one, so there are several favourites. Press “Favourite” at the one that should be the only one.",
      favouriteGone:
        "The favourite is not in this group any more. Choose another one.",
      decided:
        "Decided. The report lists the files of this group, with a tick at the favourite.",
      kept: "All photos of this group are kept.",
      oneLeft:
        "Only one photo is left besides those that are kept, so there is nothing to decide.",
    },
    openHint: "Open a photo to look closer. You can choose there too.",
    photoNumber: (number: number) => `Photo ${String(number)}`,
    isNew: "Not looked at yet",
    faces: (count: number) => counted(count, "face"),
    favourite: "Favourite",
    keepToo: "Keep this too",
    /** For screen readers, which also read buttons without what is around them. */
    buttonFor: (button: string, number: number) =>
      `${button}: photo ${String(number)}`,
    chosenBy: (by: string | null) =>
      `Chosen by ${by ?? "someone whose account was removed"}`,
    whichFile: "Which file stays?",
    keepAll: "Keep all",
    undoKeepAll: "Undo “Keep all”",
    lookedAtAll: "I have looked at all of them",
    keptPhotos: "Kept as well",
    said: {
      favourite: (number: number) =>
        `Photo ${String(number)} is the favourite now.`,
      noFavourite: "There is no favourite any more.",
      kept: (number: number) => `Photo ${String(number)} is kept too.`,
      notKept: (number: number) =>
        `Photo ${String(number)} is not kept any more.`,
      allKept: "All photos are kept.",
      noneKept: "The photos are not kept any more.",
      file: "This file stays.",
    },
    /** Single letters, as for the questions. */
    keys: { favourite: "F", keep: "K" },
    keysHint: "F chooses the favourite, and K keeps a photo too.",
    useKeys:
      "While a photo is open, choose with single keys: F for the favourite, K to keep it too",

    reportTitle: "Report on similar photos",
    nothingToReport:
      "No group has a favourite yet, so there is nothing to report.",
    totals: (groups: number, files: number, others: number, size: string) =>
      `${counted(groups, "group")}, ${counted(files, "file")}. Without a tick: ${counted(others, "file")}, ${size}.`,
    uploadsAmongThem: (uploads: number) =>
      `Uploads among them: ${numberOf(uploads)}.`,
    checked: (time: string) => `Photo folders last checked: ${time}`,
    neverChecked: "The photo folders have not been checked yet.",
    download: "Download as a CSV file",
    notesTitle: "Before you delete files",
    notes: {
      nothing: "Face deletes nothing and changes no file. This is only a list.",
      uploads:
        "Delete uploads on the page Photos. If you delete their files on the disk, Face does not notice.",
      live: "A Live Photo also has a movie file with the same name beside it. That file is not in this list.",
      after:
        "After you delete files from a photo folder, Face notices at its next check of the folder. It then asks the owner about photos that are gone.",
    },
    table: "Files of the decided groups",
    columns: {
      stays: "Stays",
      picture: "Picture",
      file: "File",
      pixels: "Width and height",
      size: "File size",
      date: "Date",
    },
    stays: "Yes",
    openFile: (path: string) => `Look at ${path}`,
    deleteInFace: "Uploaded. Delete it in Face, not on the disk.",
  },

  notFoundTitle: "Page not found",
  notFound: "There is nothing at this address.",
  toPhotos: "Go to your photos",
};
