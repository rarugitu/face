const numberOf = (count: number) => count.toLocaleString("en");
const photosOf = (count: number) =>
  count === 1 ? "1 photo" : `${numberOf(count)} photos`;
const listOf = (names: string[]) => new Intl.ListFormat("en").format(names);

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
export const text = {
  appName: "Face",
  loading: "Loading…",
  close: "Close",
  cancel: "Cancel",
  skipToContent: "Skip to content",
  mainMenu: "Main menu",
  placeNamesFrom: "Place names: shortened list from",
  geoNames: "GeoNames",
  placeNamesLicence: "CC BY 4.0",
  pageTitle: (page: string) => `${page} – Face`,

  serverProblem:
    "The app cannot be reached. Check that it is running, then try again.",
  tryAgain: "Try again",
  tooManyAttempts: (seconds: number) =>
    seconds < 60
      ? `Too many failed attempts. Try again in ${String(seconds)} seconds.`
      : `Too many failed attempts. Try again in ${String(Math.ceil(seconds / 60))} minutes.`,

  name: "Name",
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

  photos: "Photos",
  noPhotos: "There are no photos yet. Add some below.",
  scanning: "Scanning photos",
  scanFinished: "Scan finished",
  scanned: (done: number, total: number) =>
    `Scanned: ${String(done)} of ${String(total)}.`,
  found: (photos: number, faces: number) =>
    `Photos: ${String(photos)}. Faces found: ${String(faces)}.`,
  skippedPhotos: (count: number) => `Skipped: ${String(count)}.`,
  scannedPhotos: "Scanned photos",
  photoPages: "Pages of photos",
  photoPage: (page: number, pages: number) =>
    `Page ${String(page)} of ${String(pages)}`,
  newerPhotos: "Newer photos",
  olderPhotos: "Older photos",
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
    507: "There is no space left for more photos",
  } as Record<number, string>,
  uploadedPhotos: (count: number) => `Uploaded photos (${String(count)})`,
  onlyNewest: (count: number) => `Only the newest ${String(count)} are shown.`,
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

  previousPhoto: "Previous photo",
  nextPhoto: "Next photo",
  outlineFaces: "Outline faces",
  fullSize: "Full size",
  download: "Download",
  viewerKeys: "Keys: ← and → for other photos, Esc to close.",
  fullSizeKeys:
    "Look around with the arrow keys or by dragging. Esc shows the whole photo again.",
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
  file: "File",
  files: "Files",
  inFolder: (folder: string) => `Folder: ${folder}`,
  inTopFolder: "Directly in the photo folder",
  inUploads: "Uploaded",
  fileMissing: "Missing from the folder",
  noFile: "No file holds this photo any more.",
  photoSize: "Size",
  pixels: (width: number, height: number) =>
    `${String(width)} × ${String(height)} pixels`,
  faces: (count: number) => `Faces (${String(count)})`,
  noFaces: "No faces were found in this photo.",
  unnamedFace: (number: number) => `Face ${String(number)}, without a name`,
  unknownPhoto: "This photo is not in your library. It may have been removed.",
  originalProblems: {
    folder_off:
      "The original is not available, because the photo folder cannot be reached. Check that its disk is connected and turned on. You can still see the smaller preview.",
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
  newSearch: "Start a new search",
  choicesProblem:
    "The people, dates and places to choose from could not be loaded.",
  notSearchedYet: "Press Search to see the photos for these changes.",
  peopleInPhoto: "People in the photo",
  peopleNotInPhoto: "People not in the photo",
  chosenPeople: (label: string, names: string[]) =>
    `${label}: ${names.length > 0 ? listOf(names) : "none chosen"}`,
  allOfThem: "Photos that show all of the people you choose.",
  noneOfThem: "Photos that show none of the people you choose.",
  findPerson: "Find by name",
  findPersonHint: "When only one name is left, press Enter to choose it.",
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
  photoDates: (first: string, last: string) =>
    `Your photos are from ${first} to ${last}.`,
  noDate: (photos: number) => `No date (${numberOf(photos)})`,
  placeTaken: "Place",
  country: "Country",
  anyCountry: "Anywhere",
  town: "Town",
  anyTown: "Any town",
  townNotListed: "A town without photos",
  noTown: {
    none: (photos: number) => `No location (${numberOf(photos)})`,
    no_town: (photos: number) => `No town nearby (${numberOf(photos)})`,
  },
  photosFound: (count: number) => photosOf(count),
  firstPage: "First page",
  leftOut: (count: number, lack: Lack) =>
    count === 1
      ? `1 more photo fits, but has ${lackOf(lack)}.`
      : `${numberOf(count)} more photos fit, but have ${lackOf(lack)}.`,
  showLeftOut: (lack: Lack) => `Show photos with ${lackOf(lack)}`,
  nothingFound: "No photos fit this search.",
  libraryEmpty: "There are no photos in your library yet.",
  pageEmpty: "There are no more photos on this page.",
  removeOne: "You can remove a condition:",
  removeCondition: (condition: string, photos?: number) =>
    `Remove “${condition}”` +
    (photos === undefined ? "" : `: ${photosOf(photos)}`),
  removeSeveral:
    "Removing one condition is not enough. Remove several, or start a new search.",
  conditions: {
    with: (name: string) => `with ${name}`,
    without: (name: string) => `without ${name}`,
    from: (day: string) => `from ${day}`,
    to: (day: string) => `until ${day}`,
    days: (first: string, last: string) => `from ${first} to ${last}`,
    place: (name: string) => `in ${name}`,
    noDate: "no date",
    noTown: { none: "no location", no_town: "no town nearby" },
  },
  thisTown: "this town",
  townHasNoPhotos: "The town in this search has no photos any more.",
  peopleGone: (count: number) =>
    count === 1
      ? "One of the people in this search is no longer in your library. They may have been deleted, or merged with someone else."
      : `${numberOf(count)} of the people in this search are no longer in your library. They may have been deleted, or merged with others.`,
  searchWithoutThem: "Search without them",
  townGone: "The town in this search is no longer in the list of towns.",
  searchWithoutTown: "Search without the town",
  withAndWithout: (names: string[]) =>
    `This search asks for photos that show ${listOf(names)}, and also for photos that do not. No photo can be both.`,
  onlyWith: (names: string[]) => `Search for photos with ${listOf(names)}`,
  onlyWithout: (names: string[]) =>
    `Search for photos without ${listOf(names)}`,
  datesReversed: "The first day of this search is after the last day.",
  swapDates: "Swap the two days",
  dateAndNoDate:
    "This search asks for photos from certain days, and also for photos with no date. No photo can be both.",
  onlyDates: "Search by the days",
  onlyNoDate: "Search for photos with no date",
  placeAndNoPlace:
    "This search asks for photos from a certain place, and also for photos with no place. No photo can be both.",
  onlyPlace: "Search by the place",
  onlyNoPlace: "Search for photos with no place",
  wrongPage: "This page of the search does not exist.",
  tooManyPeople: "This search has too many people. Choose at most 50.",
  notUnderstood: (parts: string[]) =>
    `Face does not understand this part of the web address: ${listOf(parts)}.`,
  searchWithoutPart: "Search without that part",

  folder: "Photo folder",
  folderNotConnected:
    "No photo folder is connected. Set FACE_PHOTO_FOLDER in the file deploy/.env to the full path of a folder, then start the app again.",
  folderChecking: "Looking through the folder…",
  folderNeverChecked: "The folder has not been checked yet.",
  folderChecked: (time: string) => `Last checked: ${time}`,
  folderProblems: {
    unavailable:
      "The folder is not available. Check that its disk is connected and turned on. Nothing in your library was changed.",
    empty:
      "The folder looks empty, although it held photos before. Check that its disk is connected. Nothing in your library was changed.",
  },
  folderFiles: (files: number, waiting: number) =>
    waiting
      ? `Photos in the folder: ${String(files)}. Waiting to be scanned: ${String(waiting)}.`
      : `Photos in the folder: ${String(files)}.`,
  checkFolder: "Look for new photos",
  gonePhotos: (count: number) => `Missing photos (${String(count)})`,
  goneExplanation:
    "These photos are no longer in the folder. They stay in your library until you remove them. If you put a photo back, it is recognised again.",
  goneReplaced: "A photo that was replaced by a different one",
  remove: "Remove",
  removePhoto: (path: string) => `Remove ${path}`,
  removeAll: "Remove all in this list",
  removeTitle: "Remove from your library?",
  removeExplanation: (count: number) =>
    count === 1
      ? "This removes 1 photo from your library, with its faces and the names you gave them. This cannot be undone. No file is deleted."
      : `This removes ${String(count)} photos from your library, with their faces and the names you gave them. This cannot be undone. No files are deleted.`,
  removed: (count: number) =>
    count === 1
      ? "1 photo was removed."
      : `${String(count)} photos were removed.`,
  skippedFiles: (count: number) => `Skipped files (${String(count)})`,
  onlyFirst: (count: number) => `Only the first ${String(count)} are shown.`,
  skipReasons: {
    unsupported: "Not a kind of photo that Face can read",
    damaged: "Damaged",
    "too large": "Too large",
    "no access": "Face is not allowed to open it",
    failed: "Scanning it failed several times",
  } as Record<string, string>,
  skippedForUnknownReason: "Could not be read",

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
  keys: { yes: "Y", no: "N", "not sure": "S", undo: "U" },
  useKeys: "Answer by pressing a single key",
  yourAnswer: {
    yes: "Your last answer: yes.",
    no: "Your last answer: no.",
    "not sure": "Your last answer: not sure.",
  },
  answerUndone: "Your last answer was undone.",
  questionClosed: "The question before this one is no longer open.",
  openQuestions: (count: number) => `Open questions: ${String(count)}`,
  noQuestions:
    "There is nothing to ask right now. When Face finds a face that it is not sure about, the question appears here.",
  answersNotSaved:
    "Your last answer could not be saved. Check that the app is running, then answer again.",
  faceGone: "That face or person is no longer in your library.",

  notFoundTitle: "Page not found",
  notFound: "There is nothing at this address.",
  toPhotos: "Go to your photos",
};
