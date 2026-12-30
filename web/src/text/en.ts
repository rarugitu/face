/** Every text a user can see. Components never contain text themselves. */
export const text = {
  appName: "Face",
  loading: "Loading…",
  close: "Close",
  cancel: "Cancel",
  skipToContent: "Skip to content",
  mainMenu: "Main menu",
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
  noPhotos: "There are no photos yet.",
  photoFrom: (date: string) => `Photo from ${date}`,
  photoWithoutDate: "Photo without a date",

  notFoundTitle: "Page not found",
  notFound: "There is nothing at this address.",
  toPhotos: "Go to your photos",
};
