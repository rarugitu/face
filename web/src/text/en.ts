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
  dateTaken: "Date",
  noDate: "No date",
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
