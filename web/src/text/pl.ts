import { type Kinds, kindsOf } from "./kinds";
import type { Incomplete, Nothing, Texts } from "./texts";

/*
 * Names are written as people typed them, so no sentence may need another case of a name. Nothing
 * says whether somebody is a man or a woman either.
 */

/** Such as zdjęcie, zdjęcia, zdjęć: for 1, for 2 to 4, and for 5. */
type Forms = [one: string, few: string, many: string];

const rules = new Intl.PluralRules("pl");
function formOf(count: number, [one, few, many]: Forms): string {
  const rule = rules.select(count);
  if (rule === "one") return one;
  return rule === "few" ? few : many;
}

const numberOf = (count: number) => count.toLocaleString("pl");
const counted = (count: number, forms: Forms) =>
  `${numberOf(count)} ${formOf(count, forms)}`;
const listOf = (names: string[]) => new Intl.ListFormat("pl").format(names);

const PHOTO: Forms = ["zdjęcie", "zdjęcia", "zdjęć"];
const FILE: Forms = ["plik", "pliki", "plików"];
const GROUP: Forms = ["grupa", "grupy", "grup"];
const MOVIE: Forms = ["film", "filmy", "filmów"];
const NAMES: Record<Kinds, string> = {
  photos: "zdjęcia",
  movies: "filmy",
  both: "zdjęcia i filmy",
};
/** After "nie ma" and "5". */
const OF_NAMES: Record<Kinds, string> = {
  photos: "zdjęć",
  movies: "filmów",
  both: "zdjęć i filmów",
};
/** Such as "2 zdjęcia i 1 film". `movies` says how many of them are movies. */
function photosOf(count: number, movies = 0, nothing: Kinds = "photos") {
  if (count === 0) return `0 ${OF_NAMES[nothing]}`;
  return listOf([
    ...(count > movies ? [counted(count - movies, PHOTO)] : []),
    ...(movies > 0 ? [counted(movies, MOVIE)] : []),
  ]);
}
/** The verb in front of `photosOf` fits what follows it, such as "zniknie 5 zdjęć i 2 filmy". */
const verbBefore = (count: number, movies: number, forms: Forms) =>
  formOf(count > movies ? count - movies : count, forms);

const eitherOf = (names: string[]) =>
  new Intl.ListFormat("pl", { type: "disjunction" }).format(names);
const timeOf = (moment: string) =>
  new Date(moment).toLocaleString("pl", {
    dateStyle: "medium",
    timeStyle: "short",
  });

interface Who {
  by: string | null;
  by_you: boolean;
}

const REMOVED = "Osoba z usuniętym kontem";
const nameOf = ({ by, by_you }: Who) => (by_you ? "Ty" : (by ?? REMOVED));

interface Lack {
  date: "none" | null;
  place: "none" | "no_town" | null;
}

function lackOf({ date, place }: Lack): string {
  const things = [
    date && "daty",
    place && { none: "lokalizacji", no_town: "miejscowości w pobliżu" }[place],
  ];
  return `bez ${things.filter(Boolean).join(" i ")}`;
}

/** After "z", such as "z osobą: Anna". */
const personOrPeople = (names: string[]) =>
  `${names.length === 1 ? "osobą" : "osobami"}: ${listOf(names)}`;

const lowerFirst = (words: string) =>
  words.charAt(0).toLowerCase() + words.slice(1);

export const pl = {
  appName: "Face",
  language: "Język",
  loading: "Wczytywanie…",
  close: "Zamknij",
  cancel: "Anuluj",
  skipToContent: "Przejdź do treści",
  mainMenu: "Menu główne",
  placeNamesFrom: "Nazwy miejscowości: skrócona lista z",
  geoNames: "GeoNames",
  placeNamesLicence: "CC BY 4.0",
  softwareLicences: "Licencje oprogramowania użytego na tych stronach",
  pageTitle: (page: string) => `${page} – Face`,

  serverProblem:
    "Brak połączenia z aplikacją. Sprawdź, czy jest uruchomiona, i spróbuj ponownie.",
  tryAgain: "Spróbuj ponownie",
  tooManyAttempts: (seconds: number) => {
    const wait =
      seconds < 60
        ? counted(seconds, ["sekundę", "sekundy", "sekund"])
        : counted(Math.ceil(seconds / 60), ["minutę", "minuty", "minut"]);
    return `Zbyt wiele nieudanych prób. Spróbuj ponownie za ${wait}.`;
  },

  name: "Nazwa użytkownika",
  personName: "Imię",
  password: "Hasło",
  newPassword: "Nowe hasło",
  repeatPassword: "Powtórz hasło",
  passwordHint: "Co najmniej 10 znaków.",
  passwordsDiffer: "Podane hasła różnią się od siebie.",

  setupTitle: "Witaj w Face",
  setupIntroduction:
    "Utwórz konto właściciela. Zapisz hasło w bezpiecznym miejscu, bo nie da się go odzyskać.",
  setupButton: "Utwórz konto",
  setupAlreadyDone:
    "Konto właściciela już istnieje. Odśwież stronę, żeby się zalogować.",
  setupRefused: "Nie można użyć tej nazwy lub tego hasła. Spróbuj innych.",

  loginTitle: "Logowanie",
  loginButton: "Zaloguj się",
  loginRefused: "Nieprawidłowa nazwa użytkownika lub hasło.",
  logOut: "Wyloguj się",

  changePassword: "Zmień hasło",
  currentPassword: "Obecne hasło",
  currentPasswordWrong: "Obecne hasło jest nieprawidłowe.",
  passwordChanged:
    "Hasło zostało zmienione. W innych przeglądarkach trzeba zalogować się ponownie.",

  loginWithIam: "Zaloguj się kluczem dostępu",
  iamExplanation: (iam: string) =>
    `Otworzy się strona ${iam}, gdzie zalogujesz się kluczem dostępu (passkey). Potem wrócisz tutaj.`,
  loginWithPassword: "Zaloguj się hasłem",
  passwordExplanation: "Hasło ma tylko pierwsze konto.",
  lookWithoutLogin: "Oglądaj bez logowania",
  iamProblems: {
    failed: "Nie udało się zalogować. Spróbuj ponownie.",
    no_role:
      "Nie masz jeszcze dostępu do tej biblioteki. Poproś właściciela o rolę „family” dla Face w usłudze logowania.",
    unavailable:
      "Usługa logowania jest teraz niedostępna. Spróbuj później. Na pierwsze konto nadal można zalogować się hasłem.",
  } as Partial<Record<string, string>> & { failed: string },
  visitor: "Gość",
  needsLogin: "Zaloguj się, żeby korzystać z tej strony.",

  accounts: "Konta rodziny",
  accountsExplanation:
    "Każdy, kto ma konto, widzi te same zdjęcia, filmy i osoby. Rodzina może wyszukiwać i dodawać zdjęcia, nadawać imiona i poprawiać pomyłki. Tylko ty możesz zarządzać kontami i folderem zdjęć oraz usuwać zdjęcia dodane przez innych.",
  accountList: (count: number) => `Konta (${numberOf(count)})`,
  accountStates: { owner: "Właściciel", family: "Rodzina" },
  addAccount: "Dodaj kogoś z rodziny",
  addAccountSteps: (iam: string) => [
    `Zaproś tę osobę na stronie ${iam}, jeśli nie ma tam jeszcze klucza dostępu.`,
    "Nadaj jej tam rolę „family” dla Face.",
    "Gdy ta osoba zaloguje się tutaj, pojawi się na liście powyżej.",
  ],
  noIam:
    "Rodzina loguje się przez usługę logowania, ale żadna nie jest jeszcze skonfigurowana. Plik README aplikacji Face wyjaśnia, jak to zrobić.",
  visitors: "Bez logowania",
  visitorsMayLook: "Każdy może oglądać bibliotekę bez logowania",
  visitorsExplanation:
    "Goście widzą wszystkie zdjęcia, filmy, imiona i miejsca, mogą wyszukiwać i pobierać oryginały. Nie mogą niczego zmieniać ani dodawać.",
  visitorsWarning:
    "Dotyczy to każdego, kto może otworzyć ten adres, na przykład wszystkich gości w twojej sieci Wi-Fi. Zdjęcia i filmy twojej rodziny będzie można oglądać bez logowania.",
  visitorsLetIn: "Teraz każdy może oglądać bibliotekę.",
  visitorsKeptOut: "Teraz bibliotekę widzą tylko zalogowane osoby.",
  accountGone: "To konto zostało już usunięte.",
  removeAccount: "Usuń konto",
  removeAccountOf: (name: string) => `Usuń konto: ${name}`,
  removeAccountTitle: (name: string) => `Usunąć konto „${name}”?`,
  removeAccountExplanation: (name: string) => [
    `Najpierw odbierz tej osobie (${name}) rolę dla Face w usłudze logowania. Inaczej będzie mogła zalogować się ponownie i dostanie nowe konto.`,
    "Ta osoba zostanie wszędzie wylogowana. Tego nie można cofnąć.",
    `Zdjęcia, imiona i odpowiedzi dodane z tego konta pozostaną. Face zapomni, od kogo pochodzą, i pokaże tylko „${REMOVED}”.`,
    "Zdjęcia, filmy i twarze tej osoby też pozostaną. Możesz je usunąć na stronach „Zdjęcia” i „Osoby”. Wcześniejsze kopie zapasowe nadal zawierają to konto.",
  ],
  accountRemoved: (name: string) => `Konto „${name}” zostało usunięte.`,
  helpScan: "Pomoc w skanowaniu",
  helpScanExplanation:
    "Twój szybszy komputer może przez jakiś czas pomagać Face, na przykład przy pierwszym skanowaniu. Uruchom na nim polecenie „make help-scan”. Pojawi się kod.",
  helpScanWarning:
    "Ten komputer będzie mógł przez najwyżej 24 godziny pobierać wszystkie oryginalne zdjęcia czekające na skanowanie i odsyłać informacje o znalezionych na nich twarzach. Wpisz tylko kod, który widzisz teraz we własnym oknie poleceń. Nie wpisuj kodu, który ktoś ci przysłał.",
  helpCode: "Kod z okna poleceń",
  helpAllow: "Pozwól temu komputerowi pomagać",
  helpAllowed:
    "Ten komputer może już pomagać. Nie musisz nic więcej na nim robić.",
  helpCodeWrong:
    "Żaden komputer nie czeka z tym kodem. Kod jest ważny 10 minut, a potem pojawia się nowy.",
  helpNeedsIam:
    "Logowanie hasłem tu nie wystarczy. Żeby pozwolić komputerowi pomagać, zaloguj się kluczem dostępu.",
  helpWithoutIam:
    "To działa tylko z usługą logowania, a żadna nie jest jeszcze skonfigurowana. Plik README aplikacji Face wyjaśnia, jak to zrobić.",
  helpers: (count: number) =>
    `Komputery, które mogą teraz pomagać (${numberOf(count)})`,
  noHelpers: "W tej chwili żaden komputer nie może pomagać.",
  helperTimes: (since: string, until: string) =>
    `Od ${timeOf(since)}, najdłużej do ${timeOf(until)}`,
  helperEnd: "Zakończ",
  helperEndOf: (since: string) => `Zakończ pomoc trwającą od ${timeOf(since)}`,
  helperEnded: "Ten komputer nie może już pobierać zdjęć.",
  toHelpScan: "Pozwól innemu komputerowi pomagać w skanowaniu",
  onlyForOwner: "Z tej strony może korzystać tylko właściciel biblioteki.",

  faceHistory: "Historia",
  faceHistoryTitle: "Historia tej twarzy",
  faceIsNow: (person: { name: string | null } | null, confirmed: boolean) => {
    if (!person) return "Ta twarz nie jest teraz do nikogo przypisana.";
    if (!person.name) return "Ta twarz należy do grupy bez imienia.";
    return confirmed
      ? `To ${person.name}. Ktoś już to potwierdził.`
      : `Według Face to ${person.name}. Nikt jeszcze tego nie potwierdził.`;
  },
  noHistory: "Nie ma jeszcze żadnych odpowiedzi o tej twarzy.",
  whatWasSaid: (who: Who, yes: string[], no: string[], notSure: string[]) => {
    const neither = no.join(" ani ");
    let said = `Nie wiem, czy to ${eitherOf(notSure)}`;
    if (yes.length > 0)
      said = `To ${listOf(yes)}${no.length > 0 ? `, a nie ${neither}` : ""}`;
    else if (no.length > 0) said = `To nie ${neither}`;
    return `${nameOf(who)}: „${said}”`;
  },
  someoneWithoutName: "ktoś bez imienia",
  undoneBy: ({ by, by_you }: Who, time: string) => {
    if (by_you) return `Cofnięte przez ciebie, ${time}`;
    return by
      ? `Cofnięte przez: ${by}, ${time}`
      : `Cofnięte przez osobę z usuniętym kontem, ${time}`;
  },
  newerCounts: "Liczy się nowsza odpowiedź.",
  undoWhat: (what: string) => `Cofnij: ${what}`,
  undoExplanation:
    "Po cofnięciu odpowiedzi znów liczy się poprzednia. Jeśli jej nie ma, decyduje Face.",
  undoOnlyOwn:
    "Możesz cofać własne odpowiedzi. Właściciel może cofać odpowiedzi wszystkich.",
  historyGone:
    "W międzyczasie coś się tu zmieniło. Zamknij historię i otwórz ją ponownie.",

  photos: "Zdjęcia",
  noPhotos: "Nie ma jeszcze żadnych zdjęć. Dodaj je poniżej.",
  noPhotosForVisitors: "Nie ma jeszcze żadnych zdjęć.",
  scanning: "Skanowanie zdjęć i filmów",
  scanFinished: "Skanowanie zakończone",
  scanned: (done: number, total: number) =>
    `Zeskanowano ${numberOf(done)} z ${numberOf(total)}.`,
  scanSpeed: (perMinute: number, waiting: number) => {
    // After "około", all numbers but 1 need the same form.
    const speed =
      perMinute < 1
        ? "Mniej niż 1 zdjęcie na minutę"
        : `Około ${counted(Math.round(perMinute), ["zdjęcia", "zdjęć", "zdjęć"])} na minutę`;
    const minutes = waiting / perMinute;
    const left =
      minutes < 1
        ? "została niecała minuta"
        : minutes < 90
          ? `zostało około ${counted(Math.round(minutes), ["minuty", "minut", "minut"])}`
          : `zostało około ${counted(Math.round(minutes / 60), ["godziny", "godzin", "godzin"])}`;
    return `${speed}, ${left}.`;
  },
  moviesWaiting: (movies: number, afterPhotos: boolean) =>
    afterPhotos
      ? `Filmy w kolejce: ${numberOf(movies)}. Zostaną przeskanowane po zdjęciach.`
      : `Filmy w kolejce: ${numberOf(movies)}. Długi film może zająć wiele minut.`,
  found: (photos: number, faces: number, movies = 0) =>
    `Zdjęcia: ${numberOf(photos - movies)}.` +
    (movies > 0 ? ` Filmy: ${numberOf(movies)}.` : "") +
    ` Znalezione twarze: ${numberOf(faces)}.`,
  skippedPhotos: (count: number) => `Pominięte pliki: ${numberOf(count)}.`,
  scannedPhotos: (kinds: Kinds = "photos") => `Zeskanowane ${NAMES[kinds]}`,
  photoPages: "Strony",
  photoPage: (page: number, pages: number) =>
    `Strona ${numberOf(page)} z ${numberOf(pages)}`,
  newerPhotos: "Nowsze",
  olderPhotos: "Starsze",
  addPhotos: "Dodaj zdjęcia",
  addPhotosHint:
    "Możesz też upuścić je w dowolnym miejscu tej strony. JPEG, PNG, WebP i HEIC, każde do 300 MB.",
  addPhotosFromMac:
    "W aplikacji Zdjęcia na Macu wybierz Plik > Eksportuj > Eksportuj niezmodyfikowane oryginały i dodaj zapisane pliki. Zdjęcia przeciągnięte prosto z tej aplikacji bywają mniejszymi kopiami o dziwnych nazwach.",
  uploading: (current: number, total: number) =>
    `Dodawanie ${numberOf(current)} z ${numberOf(total)}…`,
  uploaded: (added: number, known: number) =>
    [
      added > 0 || known === 0 ? `Dodane zdjęcia: ${numberOf(added)}.` : "",
      known > 0 ? `Dodane już wcześniej: ${numberOf(known)}.` : "",
    ]
      .filter(Boolean)
      .join(" "),
  notUploaded: (count: number) => `Nie dodano (${numberOf(count)})`,
  uploadProblems: {
    413: "Za duży plik",
    415: "Face nie odczytuje plików tego rodzaju",
    422: "Uszkodzony plik",
    503: "Dysk na dodawane zdjęcia jest niedostępny. Spróbuj później.",
    507: "Nie ma już miejsca na kolejne zdjęcia",
  } as Record<number, string>,
  uploadedPhotos: (count: number) => `Dodane zdjęcia (${numberOf(count)})`,
  onlyNewest: (count: number) =>
    `Lista pokazuje tylko najnowsze (${numberOf(count)}).`,
  deleteOnlyOwn:
    "Możesz usuwać zdjęcia, których nie dodał nikt inny. O usunięcie pozostałych poproś właściciela.",
  scanStates: {
    waiting: "Czeka na skanowanie",
    done: "Zeskanowane",
    skipped: "Pominięte",
  },
  skippedBecause: (reason: string) => `Pominięte: ${lowerFirst(reason)}`,
  delete: "Usuń",
  deletePhoto: (name: string) => `Usuń: ${name}`,
  deleteTitle: "Usunąć to zdjęcie?",
  deleteExplanation: (name: string) =>
    `„${name}” zniknie z Face razem z twarzami i nadanymi im imionami. Tego nie można cofnąć.`,
  deleted: (name: string) => `Usunięto: ${name}.`,
  photoFrom: (date: string) => `Zdjęcie z ${date}`,
  photoWithoutDate: "Zdjęcie bez daty",
  movieFrom: (date: string) => `Film z ${date}`,
  movieWithoutDate: "Film bez daty",
  withLength: (movie: string, seconds: number) => {
    const parts: [number, Forms][] = [
      [Math.floor(seconds / 3600), ["godzina", "godziny", "godzin"]],
      [Math.floor(seconds / 60) % 60, ["minuta", "minuty", "minut"]],
      [seconds % 60, ["sekunda", "sekundy", "sekund"]],
    ];
    const some = parts.filter(([count]) => count > 0);
    return `${movie}, długość: ${listOf(some.map(([count, forms]) => counted(count, forms)))}`;
  },

  previousPhoto: "Poprzednie",
  nextPhoto: "Następne",
  outlineFaces: "Pokaż twarze",
  fullSize: "Pełny rozmiar",
  download: "Pobierz",
  viewerKeys: "Klawisze: ← i → zmieniają zdjęcie, Esc zamyka.",
  fullSizeKeys:
    "Przesuwaj zdjęcie strzałkami albo myszą. Esc znów pokazuje całe zdjęcie.",
  viewerFingers:
    "Przesuń palcem w bok, żeby zmienić zdjęcie. Rozsuń na nim dwa palce, żeby je powiększyć.",
  fullSizeFingers:
    "Przesuwaj zdjęcie jednym palcem, a dwoma zmieniaj powiększenie. Przycisk „Pełny rozmiar” znów pokazuje całe zdjęcie.",
  play: "Odtwórz",
  playFrom: (time: string) => `Odtwórz od ${time}`,
  movieKeys:
    "Klawisze: ← i → pokazują inne zdjęcia i filmy, Esc zamyka. W odtwarzaczu strzałki mogą przewijać film.",
  movieFingers:
    "Przesuń obraz palcem w bok, żeby zobaczyć inne zdjęcia i filmy. Na dole odtwarzacza działają jego przyciski.",
  cannotBePlayed:
    "Ta przeglądarka nie potrafi odtworzyć tego filmu. Możesz obejrzeć kadry albo pobrać film i otworzyć go w innej aplikacji.",
  movieStopped:
    "Nie udało się wczytać dalszej części filmu. Naciśnij „Odtwórz”, żeby spróbować ponownie.",
  movieProblems: {
    folder_off:
      "Filmu nie można teraz odtworzyć, bo nie ma połączenia z dyskiem, na którym się znajduje. Sprawdź, czy dysk lub NAS jest podłączony i włączony, i ponownie naciśnij „Odtwórz”. Nadal możesz oglądać kadry.",
    no_access:
      "Filmu nie można odtworzyć, bo Face nie ma prawa go otworzyć. Nadal możesz oglądać kadry.",
    changed:
      "Filmu nie można odtworzyć, bo jego plik się zmienił. Poszukaj nowych zdjęć i filmów w folderze zdjęć. Nadal możesz oglądać kadry.",
    gone: "Filmu nie można odtworzyć, bo jego plik został przeniesiony lub usunięty. Nadal możesz oglądać kadry.",
  },
  inMovie: "Kto i kiedy jest w filmie",
  noFacesInMovie: "W tym filmie nie znaleziono twarzy.",
  inYourSearch: "Z wyszukiwania",
  playMoment: (name: string, times: string) => `Odtwórz ${times}, ${name}`,
  picture: "Kadr",
  pictureOfMoment: (name: string, times: string) => `Kadr: ${name}, ${times}`,
  stillOf: (name: string, time: string) => `${name}, kadr z ${time}`,
  movieLength: "Długość",
  photoArea: "Zdjęcie w pełnym rozmiarze",
  loadingFullSize: "Wczytywanie pełnego rozmiaru…",
  photoAndFaces: (photo: string, names: string[], unnamed: number) => {
    const others =
      unnamed > 0
        ? [
            counted(unnamed, [
              "twarz bez imienia",
              "twarze bez imienia",
              "twarzy bez imienia",
            ]),
          ]
        : [];
    const all = listOf([...names, ...others]);
    return all ? `${photo}, na nim: ${all}` : photo;
  },
  photoDetails: "Szczegóły",
  photoDate: "Data",
  withoutDate: "Brak daty",
  place: "Miejsce",
  near: (places: string[]) => `W pobliżu: ${places.join(", ")}`,
  noTownNearby: "Z dala od miejscowości",
  noLocation: "Brak lokalizacji",
  showOnMap: "Pokaż na mapie",
  file: "Plik",
  files: "Pliki",
  inFolder: (folder: string) => `Folder: ${folder}`,
  inTopFolder: "Bezpośrednio w folderze zdjęć",
  inUploads: "Dodane w Face",
  fileMissing: "Nie ma go już w folderze",
  noFile: (kind: "photo" | "movie") =>
    `Nie ma już żadnego pliku z tym ${kind === "movie" ? "filmem" : "zdjęciem"}.`,
  moreCopies: (count: number) =>
    `Jeszcze ${counted(count, ["kopia", "kopie", "kopii"])}`,
  copies: "Kopie",
  shownOnce: (count: number) =>
    `Face pokazuje to zdjęcie tylko raz. ${formOf(count, ["Jest", "Są", "Jest"])} jeszcze ${counted(count, ["inna kopia", "inne kopie", "innych kopii"])}.`,
  hiddenCopy:
    "To jest kopia. Nie ma jej na listach, bo Face pokazuje każde zdjęcie tylko raz.",
  copyInLists: "Ta kopia jest na listach.",
  openCopy: (what: string) => `Zobacz tę kopię: ${what}`,
  notTheSame: "To inne zdjęcie",
  notTheSameAs: (what: string) => `To inne zdjęcie: ${what}`,
  notTheSameExplanation:
    "Jeśli któraś kopia to tak naprawdę inne zdjęcie, naciśnij „To inne zdjęcie”. Face pokaże wtedy oba i już ich nie połączy.",
  shownBoth: "Face pokazuje teraz oba zdjęcia.",
  differentPictures: "Inne zdjęcia",
  saidDifferent: (who: Who, time: string) =>
    `${nameOf(who)}: „To inne zdjęcie”, ${time}`,
  openOther: "Zobacz drugie zdjęcie",
  differentUndone:
    "Cofnięto. Jeśli Face nadal uzna, że to to samo zdjęcie, pokaże je tylko raz.",
  copiesChanged: "W międzyczasie coś się tu zmieniło.",
  photoSize: "Rozmiar",
  pixels: (width: number, height: number) =>
    `${String(width)} × ${String(height)} pikseli`,
  faces: (count: number) => `Twarze (${numberOf(count)})`,
  noFaces: "Na tym zdjęciu nie znaleziono twarzy.",
  aboutPerson: (name: string) => `O osobie: ${name}`,
  nameThisFace: "Kto to jest?",
  sameGroup: "Ta sama osoba",
  unnamedFace: (number: number) => `Twarz ${String(number)}, bez imienia`,
  unknownPhoto: "Tego zdjęcia nie ma w bibliotece. Być może zostało usunięte.",
  originalProblems: {
    folder_off:
      "Oryginał jest niedostępny, bo nie ma połączenia z dyskiem, na którym się znajduje. Sprawdź, czy dysk lub NAS jest podłączony i włączony. Nadal widać mniejszy podgląd.",
    no_access:
      "Oryginał jest niedostępny, bo Face nie ma prawa go otworzyć. Nadal widać mniejszy podgląd.",
    changed:
      "Oryginał jest niedostępny, bo jego plik się zmienił. Poszukaj nowych zdjęć w folderze zdjęć. Nadal widać mniejszy podgląd.",
    gone: "Oryginał jest niedostępny, bo jego plik został przeniesiony lub usunięty. Nadal widać mniejszy podgląd.",
  },
  cannotBeShown:
    "Nie można pokazać pełnego rozmiaru. Nadal możesz pobrać oryginał.",

  search: "Szukaj",
  searchButton: "Szukaj",
  changeSearch: "Zmień wyszukiwanie",
  searchedFor: (conditions: string[], kinds: Kinds = "photos") => {
    const what = NAMES[kinds].replace(/^./, (letter) => letter.toUpperCase());
    return [what, conditions.join(", ")].filter(Boolean).join(" – ");
  },
  newSearch: "Zacznij od nowa",
  choicesProblem: "Nie udało się wczytać osób, dat i miejsc do wyboru.",
  notSearchedYet: "Naciśnij „Szukaj”, żeby zobaczyć wyniki po tych zmianach.",
  photosOrMovies: "Zdjęcia czy filmy",
  showKinds: {
    "": "Zdjęcia i filmy",
    photo: "Tylko zdjęcia",
    movie: "Tylko filmy",
  },
  peopleInPhoto: (kinds: Kinds = "photos") =>
    `Kto jest na ${{ photos: "zdjęciu", movies: "filmie", both: "zdjęciu lub filmie" }[kinds]}`,
  peopleNotInPhoto: (kinds: Kinds = "photos") =>
    `Kogo nie ma na ${{ photos: "zdjęciu", movies: "filmie", both: "zdjęciu ani filmie" }[kinds]}`,
  chosenPeople: (label: string, names: string[]) =>
    `${label}: ${names.length > 0 ? listOf(names) : "nie wybrano"}`,
  allOfThem: "Każdy wynik pokazuje wszystkie wybrane osoby.",
  noneOfThem: "Żaden wynik nie pokazuje wybranych osób.",
  findPerson: "Szukaj po imieniu",
  findPersonHint:
    "Gdy zostanie tylko jedno imię, naciśnij Enter, żeby je wybrać.",
  openPersonHint:
    "Gdy zostanie tylko jedno imię, naciśnij Enter, żeby je otworzyć.",
  peopleFound: (count: number) =>
    `Znaleziono ${counted(count, ["imię", "imiona", "imion"])}.`,
  personChosen: (name: string) => `Wybrano: ${name}.`,
  withPhotos: (name: string, photos: number) => `${name} (${numberOf(photos)})`,
  nobodyNamed:
    "Nikomu nie nadano jeszcze imienia. Gdy to zrobisz, znajdziesz te osoby tutaj.",
  personWithoutName: "Osoba bez imienia",
  personNotListed: "Osoba spoza listy",
  dateTaken: "Data",
  firstDay: "Od",
  lastDay: "Do",
  photoDates: (first: string, last: string, kinds: Kinds = "photos") =>
    `${{ photos: "Zdjęcia", movies: "Filmy", both: "Zdjęcia i filmy" }[kinds]} w bibliotece pochodzą z okresu od ${first} do ${last}.`,
  noDate: (photos: number) => `Bez daty (${numberOf(photos)})`,
  placeTaken: "Miejsce",
  country: "Kraj",
  anyCountry: "Dowolny kraj",
  town: "Miejscowość",
  anyTown: "Dowolna miejscowość",
  townNotListed: "Miejscowość spoza listy",
  noTown: {
    none: (photos: number) => `Bez lokalizacji (${numberOf(photos)})`,
    no_town: (photos: number) => `Z dala od miejscowości (${numberOf(photos)})`,
  },
  photosFound: (count: number, movies = 0, nothing: Kinds = "photos") =>
    photosOf(count, movies, nothing),
  firstPage: "Pierwsza strona",
  leftOut: (count: number, lack: Lack, movies = 0) =>
    `${verbBefore(count, movies, ["Może", "Mogą", "Może"])} pasować jeszcze ${photosOf(count, movies)} ${lackOf(lack)}.`,
  showLeftOut: (lack: Lack, kinds: Kinds = "photos") =>
    `Pokaż ${NAMES[kinds]} ${lackOf(lack)}`,
  nothingFound: (kinds: Kinds = "photos") =>
    `Nie znaleziono takich ${kinds === "both" ? "zdjęć ani filmów" : OF_NAMES[kinds]}.`,
  libraryEmpty: "W bibliotece nie ma jeszcze żadnych zdjęć.",
  pageEmpty: "Na tej stronie nic już nie ma.",
  removeOne: "Możesz usunąć jeden z warunków:",
  removeCondition: (
    condition: string,
    photos?: number,
    movies = 0,
    nothing: Kinds = "photos",
  ) =>
    `Usuń „${condition}”` +
    (photos === undefined ? "" : `: ${photosOf(photos, movies, nothing)}`),
  removeSeveral:
    "Usunięcie jednego warunku nie wystarczy. Usuń kilka albo zacznij od nowa.",
  conditions: {
    with: (name: string) => `z osobą: ${name}`,
    without: (name: string) => `bez osoby: ${name}`,
    from: (day: string) => `od ${day}`,
    to: (day: string) => `do ${day}`,
    days: (first: string, last: string) => `od ${first} do ${last}`,
    place: (name: string) => `miejsce: ${name}`,
    kind: { photo: "tylko zdjęcia", movie: "tylko filmy" },
    noDate: "bez daty",
    noTown: { none: "bez lokalizacji", no_town: "z dala od miejscowości" },
  },
  thisTown: "ta miejscowość",
  townHasNoPhotos: "W bibliotece nie ma już nic z wybranej miejscowości.",
  peopleGone: (count: number) =>
    count === 1
      ? "Jednej z szukanych osób nie ma już w bibliotece. Mogła zostać usunięta albo połączona z inną."
      : `W bibliotece nie ma już ${numberOf(count)} z szukanych osób. Mogły zostać usunięte albo połączone z innymi.`,
  searchWithoutThem: "Szukaj bez brakujących osób",
  townGone: "Szukanej miejscowości nie ma już na liście.",
  searchWithoutTown: "Szukaj bez tej miejscowości",
  withAndWithout: (names: string[]) =>
    names.length === 1
      ? `Szukasz z tą samą osobą i zarazem bez niej: ${listOf(names)}. To niemożliwe.`
      : `Szukasz z tymi samymi osobami i zarazem bez nich: ${listOf(names)}. To niemożliwe.`,
  onlyWith: (names: string[]) => `Szukaj z ${personOrPeople(names)}`,
  onlyWithout: (names: string[]) =>
    `Szukaj bez ${names.length === 1 ? "osoby" : "osób"}: ${listOf(names)}`,
  datesReversed: "Pierwszy dzień jest późniejszy niż ostatni.",
  swapDates: "Zamień te dni miejscami",
  dateAndNoDate: "Szukasz według dni i zarazem bez daty. To niemożliwe.",
  onlyDates: "Szukaj według dni",
  onlyNoDate: "Szukaj bez daty",
  placeAndNoPlace:
    "Szukasz według miejsca i zarazem bez miejsca. To niemożliwe.",
  onlyPlace: "Szukaj według miejsca",
  onlyNoPlace: "Szukaj bez miejsca",
  wrongPage: "Nie ma takiej strony wyników.",
  tooManyPeople: "Za dużo osób naraz. Wybierz najwyżej 50.",
  notUnderstood: (parts: string[]) =>
    `Face nie rozumie ${parts.length === 1 ? "tej części" : "tych części"} adresu strony: ${listOf(parts)}.`,
  searchWithoutPart: "Szukaj bez tego",

  location: "Mapa",
  map: (kinds: Kinds = "photos") =>
    `Mapa ${{ photos: "ze zdjęciami", movies: "z filmami", both: "ze zdjęciami i filmami" }[kinds]}`,
  mapKeys:
    "Przeciągaj mapę, żeby ją przesuwać, a kółkiem myszy zmieniaj powiększenie. Na klawiaturze przejdź do mapy, a potem używaj strzałek oraz klawiszy + i −.",
  mapFingers:
    "Przesuwaj mapę jednym palcem, a dwoma zmieniaj powiększenie. Dotknij kółka, żeby zobaczyć, co się w nim kryje.",
  zoomIn: "Przybliż",
  zoomOut: "Oddal",
  showAllOnMap: "Pokaż wszystko",
  skipMap: "Pomiń mapę",
  numberOnMap: (photos: number) => numberOf(photos),
  photosHere: (photos: number, movies = 0) =>
    `${photosOf(photos, movies)} na tej części mapy`,
  photosNear: (photos: number, town: string | null, movies = 0) =>
    town
      ? `${photosOf(photos, movies)} w pobliżu: ${town}`
      : `${photosOf(photos, movies)} z dala od miejscowości`,
  photosIn: (photos: number, place: string, movies = 0) =>
    place ? `${place}: ${photosOf(photos, movies)}` : photosOf(photos, movies),
  placeIsEmpty: "Nic już tu nie ma.",
  noPhotosOnMap: (kinds: Kinds = "photos") =>
    `${{ photos: "Żadne zdjęcie", movies: "Żaden film", both: "Żadne zdjęcie ani film" }[kinds]} nie ma zapisanego miejsca, więc mapa jest pusta. Wiele telefonów zapisuje miejsce, jeśli się im na to pozwoli.`,
  notOnMap: (photos: number, movies = 0) => {
    // After "5 zdjęć i 1 film", the verb is about both.
    const have =
      kindsOf(photos, movies) === "both"
        ? "mają"
        : formOf(photos, ["ma", "mają", "ma"]);
    return `${photosOf(photos, movies)} nie ${have} lokalizacji, więc nie widać ${photos === 1 ? "go" : "ich"} na mapie.`;
  },
  showNotOnMap: (kinds: Kinds = "photos") =>
    `Pokaż ${NAMES[kinds]} bez lokalizacji`,
  countriesAndTowns: "Kraje i miejscowości",
  townsIn: (country: string, towns: number) =>
    `Miejscowości: ${country} (${numberOf(towns)})`,
  outlinesFrom: "Linie brzegowe, jeziora i granice:",
  naturalEarth: "Natural Earth",

  findSimilar: "Znajdź podobne twarze",
  similarFaces: "Podobne twarze",
  exampleFace: "Szukana twarz",
  photoOfExample: "Zdjęcie z tą twarzą",
  movieOfExample: (time: string) => `Film z tą twarzą, od ${time}`,
  similarFound: (count: number, movies = 0) =>
    count === 0
      ? "Nie znaleziono podobnych twarzy"
      : `${photosOf(count, movies)} z podobnymi twarzami`,
  similarFoundFor: (face: string, found: string) => `${face}: ${found}`,
  onlySimilar:
    "Najbardziej podobne twarze są na początku. Są podobne, ale to nie zawsze ta sama osoba. Im dalej, tym mniejsza pewność.",
  nothingSimilar:
    "W bibliotece nie ma wystarczająco podobnej twarzy. Spróbuj użyć zdjęcia, na którym twarz jest większa, ostrzejsza albo widoczna z przodu.",
  ruledOut: (count: number, movies = 0) =>
    `Pominięto ${photosOf(count, movies)}, bo ktoś już zaznaczył, że to inna osoba.`,
  whoIsExample: (name: string | null | undefined, confirmed: boolean) => {
    if (!name) return "Ta twarz nie ma jeszcze imienia.";
    return confirmed ? `To ${name}.` : `Według Face to ${name}.`;
  },
  thisIs: (name: string) => `To ${name}`,
  someoneElseIs: "A może to ktoś inny?",
  alsoChosen: (count: number) => `Inne zaznaczone twarze: ${numberOf(count)}`,
  chooseSimilar:
    "Zaznacz twarze tej samej osoby, a potem powyżej podaj, kto to jest. Wszystkie zapiszą się razem.",
  sameAsExample: "Ta sama osoba",
  similarFace: (name: string | undefined, photo: string) =>
    name ? `${name}, ${lowerFirst(photo)}` : photo,
  similarProblems: {
    unknown_face:
      "Tej twarzy nie ma już w bibliotece. Być może jej zdjęcie lub film usunięto.",
    face_not_ready:
      "To zdjęcie nie jest jeszcze gotowe. Spróbuj ponownie po zakończeniu skanowania.",
    other_model:
      "W międzyczasie zmieniła się wersja Face. Wybierz zdjęcie jeszcze raz.",
    wrong_page: "Nie ma takiej strony wyników.",
  } as Record<string, string>,
  similarRefused: "Face nie może szukać tej twarzy.",
  searchWithPhoto: "Szukaj według zdjęcia",
  exampleIntroduction:
    "Wybierz czyjeś zdjęcie, żeby znaleźć zdjęcia i filmy z podobną twarzą. Posłuży ono tylko do tego wyszukiwania. Face zapomni je, gdy opuścisz lub odświeżysz tę stronę, chyba że dodasz je do biblioteki.",
  chooseExample: "Wybierz zdjęcie",
  chooseExampleHint:
    "Możesz też upuścić je w dowolnym miejscu tej strony. JPEG, PNG, WebP lub HEIC, do 300 MB.",
  lookingForFaces: "Szukanie twarzy…",
  examplePhoto: "Wybrane zdjęcie",
  probably: (name: string, number?: number) =>
    number === undefined
      ? `Prawdopodobnie ${name}`
      : `Twarz ${String(number)}, prawdopodobnie ${name}`,
  facesInExample: (count: number, name?: string) => {
    if (count === 0)
      return "Na tym zdjęciu nie znaleziono twarzy. Spróbuj użyć takiego, na którym twarz jest większa albo widoczna z przodu.";
    const found = `Znaleziono ${counted(count, ["twarz", "twarze", "twarzy"])}.`;
    if (count === 1)
      return name ? `${found} To prawdopodobnie ${name}.` : found;
    return `${found} Wybierz tę, której chcesz szukać.`;
  },
  chooseFace: "Twarze na wybranym zdjęciu",
  exampleProblems: {
    413: "To zdjęcie jest za duże. Może mieć do 300 MB i 200 megapikseli.",
    415: "Face nie odczytuje plików tego rodzaju. Wybierz plik JPEG, PNG, WebP lub HEIC.",
    422: "To zdjęcie jest uszkodzone i nie można go odczytać.",
    503: "Nie udało się poszukać twarzy na tym zdjęciu. Jeśli jest bardzo duże, spróbuj użyć mniejszej kopii.",
  } as Record<number, string>,
  exampleNotKept: "To zdjęcie nie zostało dodane do biblioteki.",
  addExample: "Dodaj to zdjęcie do biblioteki",
  exampleStates: {
    busy: "Dodawanie zdjęcia…",
    added: "Zdjęcie jest już w bibliotece i wkrótce zostanie zeskanowane.",
    known: "To zdjęcie było już wcześniej w bibliotece.",
  },

  storage: "Dysk",
  nightlyBackup: "Codzienna kopia zapasowa",
  noNightlyBackup:
    "Ta instalacja nie robi codziennych kopii zapasowych. Plik README wyjaśnia, jak zrobić kopię samodzielnie.",
  backupExplanation:
    "Face codziennie zapisuje na serwerze NAS swoją bazę danych: imiona, odpowiedzi, twarze i konta. Zdjęć ani filmów w niej nie ma.",
  backupWarnings: {
    failed: "Ostatnia codzienna kopia zapasowa się nie udała.",
    old: "Od ponad doby nie powstała żadna kopia zapasowa.",
    never: "Nie ma jeszcze żadnej codziennej kopii zapasowej.",
  },
  backupProblems: {
    folder:
      "Nie można użyć folderu na kopie zapasowe. Sprawdź, czy NAS jest włączony i podłączony.",
    "no space": "Brakuje wolnego miejsca.",
    damaged:
      "Kopia dotarła na NAS uszkodzona. Sprawdź jego dyski i kabel sieciowy.",
    failed: "Więcej informacji jest w dzienniku kopii zapasowej.",
  },
  lastBackup: (time: string) => `Ostatnia udana kopia zapasowa: ${time}.`,
  noGoodBackup: "Nie ma jeszcze żadnej udanej kopii zapasowej.",
  backupSize: (size: string) => `Rozmiar: ${size}.`,
  aboutBackup: "Więcej o kopii zapasowej",
  spaceUsed: "Zajęte miejsce",
  spaceOf: {
    folder: "Zdjęcia w folderze",
    uploads: "Dodane zdjęcia",
    previews: "Podglądy",
    database: "Baza danych",
  },
  spaceNotCounted: "jeszcze nie obliczono",
  size: (bytes: number) => {
    if (bytes >= 999_500_000) {
      const digits = { minimumFractionDigits: 1, maximumFractionDigits: 1 };
      return `${(bytes / 1e9).toLocaleString("pl", digits)} GB`;
    }
    if (bytes >= 1_000_000) return `${numberOf(Math.round(bytes / 1e6))} MB`;
    return bytes ? "mniej niż 1 MB" : "0 MB";
  },

  folder: "Folder zdjęć",
  folderNotConnected:
    "Żaden folder zdjęć nie jest podłączony. W pliku deploy/.env ustaw FACE_PHOTO_FOLDER na pełną ścieżkę folderu, a potem uruchom aplikację ponownie.",
  foldersNotConnected:
    "Żaden folder zdjęć nie jest podłączony. Plik docs/PI.md wyjaśnia, jak podłączyć foldery z serwera NAS.",
  folderChecking: "Przeglądanie folderu…",
  foldersChecking: "Przeglądanie folderów…",
  folderNeverChecked: "Folder nie był jeszcze sprawdzany.",
  folderChecked: (time: string) => `Ostatnie sprawdzenie: ${time}`,
  folderProblems: {
    unavailable:
      "Folder jest niedostępny. Sprawdź, czy jego dysk lub NAS jest podłączony i włączony. W bibliotece nic się nie zmieniło.",
    empty:
      "Folder wydaje się pusty, choć wcześniej coś w nim było. Sprawdź, czy jego dysk lub NAS jest podłączony. W bibliotece nic się nie zmieniło.",
  },
  oneFolderProblems: {
    unavailable:
      "Niedostępny. Sprawdź, czy NAS jest włączony i czy Face nadal może czytać ten folder. W bibliotece nic się nie zmieniło.",
    empty:
      "Ten folder wydaje się teraz pusty, choć wcześniej coś w nim było. Sprawdź go na serwerze NAS. W bibliotece nic się nie zmieniło.",
    alwaysEmpty:
      "Nic tu jeszcze nie ma. Jeśli coś powinno tu być, sprawdź, czy folder jest podłączony.",
  },
  problemFolders: (names: string[]) =>
    names.length === 1
      ? `Część plików musi poczekać, bo ten folder jest niedostępny: ${names.join("")}. Pozostałe są w tym czasie skanowane.`
      : `Część plików musi poczekać, bo te foldery są niedostępne: ${names.join(", ")}. Pozostałe są w tym czasie skanowane.`,
  oneFolderChecking: "Trwa przeglądanie…",
  oneFolderFiles: (files: number, waiting: number, movies = 0) =>
    `Zdjęcia: ${numberOf(files - movies)}.` +
    (movies ? ` Filmy: ${numberOf(movies)}.` : "") +
    (waiting ? ` Czekają na skanowanie: ${numberOf(waiting)}.` : ""),
  allFolders: "Twoje foldery zdjęć",
  oldFolders: "Odłączone",
  oldFoldersExplanation:
    "Te foldery zostały odłączone. Ich zdjęcia i filmy pozostaną w bibliotece, dopóki ich tu nie usuniesz. Jeśli podłączysz folder ponownie pod tą samą nazwą, Face będzie go dalej używać.",
  onlyHere: (photos: number, movies = 0) =>
    photos === 0
      ? "Cała jego zawartość jest w bibliotece także z innych miejsc."
      : `Tylko w tym folderze: ${photosOf(photos, movies)}.`,
  removeFolder: (name: string) => `Usuń: ${name}`,
  removeFolderTitle: (name: string) => `Usunąć „${name}” z biblioteki?`,
  removeFolderExplanation: (photos: number, movies = 0) =>
    photos === 0
      ? "Z biblioteki nic nie zniknie, bo wszystko jest w niej także z innych miejsc. Pliki nie zostaną usunięte."
      : `Z biblioteki ${verbBefore(photos, movies, ["zniknie", "znikną", "zniknie"])} ${photosOf(photos, movies)} razem z twarzami i nadanymi im imionami. Tego nie można cofnąć. Pliki nie zostaną usunięte.` +
        (photos === 1 ? "" : " Może to potrwać kilka minut."),
  folderIsBack:
    "Ten folder jest znów podłączony, więc nic nie zostało usunięte.",
  folderFiles: (files: number, waiting: number, movies = 0) =>
    `W folderze: ${photosOf(files, movies)}.` +
    (waiting ? ` Czekają na skanowanie: ${numberOf(waiting)}.` : ""),
  checkFolder: "Poszukaj nowych zdjęć i filmów",
  gonePhotos: (count: number, movies = 0) =>
    `Brakujące ${NAMES[kindsOf(count, movies)]} (${numberOf(count)})`,
  goneExplanation:
    "Nie ma ich już w folderze, ale pozostaną w bibliotece, dopóki ich nie usuniesz. Jeśli plik wróci do folderu, Face go rozpozna.",
  goneWait:
    "Face nadal przegląda foldery. Plik mógł trafić do jednego z następnych, więc usuwanie będzie możliwe dopiero potem.",
  goneMaybeMoved:
    "Nie wszystkie foldery są teraz dostępne. Jeśli przeniesiono pliki do któregoś z nich, poczekaj, aż wróci. Inaczej przepadną imiona nadane osobom, które na nich są.",
  goneReplaced: "Plik, który zastąpiono innym",
  remove: "Usuń",
  removePhoto: (path: string) => `Usuń: ${path}`,
  removeAll: "Usuń wszystkie z tej listy",
  removeTitle: "Usunąć z biblioteki?",
  removeExplanation: (count: number, movies = 0) =>
    `Z biblioteki ${verbBefore(count, movies, ["zniknie", "znikną", "zniknie"])} ${photosOf(count, movies)} razem z twarzami i nadanymi im imionami. Tego nie można cofnąć. Pliki nie zostaną usunięte.`,
  removed: (count: number, kinds: Kinds = "photos") =>
    kinds === "both"
      ? `Usunięto z biblioteki: ${numberOf(count)}.`
      : `Usunięto ${photosOf(count, kinds === "movies" ? count : 0, kinds)}.`,
  skippedFiles: (count: number) => `Pominięte pliki (${numberOf(count)})`,
  onlyFirst: (count: number) =>
    `Lista pokazuje tylko początek (${numberOf(count)}).`,
  skipReasons: {
    unsupported: "Nieobsługiwany rodzaj pliku",
    damaged: "Uszkodzony plik",
    "too large": "Za duży plik",
    "no access": "Brak prawa do otwarcia pliku",
    failed: "Skanowanie kilka razy się nie udało",
  } as Record<string, string>,
  skippedForUnknownReason: "Nie udało się odczytać pliku",

  people: "Osoby",
  photoCount: (count: number, movies = 0) => photosOf(count, movies),
  peopleBeforePhotos:
    "Nie ma jeszcze żadnych zdjęć. Gdy je dodasz, Face poszuka na nich osób.",
  peopleDuringScan:
    "Face nadal szuka osób. Będą pojawiać się tu automatycznie.",
  noPeople:
    "Nie ma jeszcze kogo pokazać. Osoby pojawią się tutaj, gdy Face znajdzie tę samą twarz co najmniej dwa razy.",
  groups: (count: number) => `Kto to jest? (${numberOf(count)})`,
  groupsHint:
    "W każdej grupie są podobne do siebie twarze. Wpisz imię i naciśnij Enter, żeby przejść do następnej grupy. Jeśli ktoś ma kilka grup, nadaj im wszystkim to samo imię.",
  groupsForVisitors: (count: number) => `Bez imienia (${numberOf(count)})`,
  noGroups: "Wszystkie grupy mają imię albo są ukryte.",
  updateList: "Odśwież listę",
  moreGroups: "Pokaż więcej grup",
  whoIsGroup: (number: number) => `Grupa ${String(number)}: kto to jest?`,
  facesOfGroup: (number: number) => `Zobacz twarze z grupy ${String(number)}`,
  groupNumber: (number: number) => `Grupa ${String(number)}`,
  chooseGroup: (number: number) => `Zaznacz grupę ${String(number)}`,
  chooseAll: "Zaznacz wszystkie",
  chooseNone: "Odznacz wszystkie",
  hideChosen: (count: number) => `Ukryj zaznaczone grupy (${numberOf(count)})`,
  groupGone:
    "Ta grupa się zmieniła. Odśwież listę, żeby zobaczyć, co się z nią stało.",
  saveName: "Zapisz",
  knownPeople: "Osoby o tym imieniu",
  named: (name: string) => `Zapisano jako ${name}.`,
  hiddenNow: "Ukryta",
  groupsHidden: (count: number) =>
    `Ukryto ${counted(count, ["grupę", "grupy", "grup"])}.`,
  hiddenPeople: (count: number) => `Ukryte (${numberOf(count)})`,
  groupWithoutName: "Grupa bez imienia",
  showAgain: "Pokaż znowu",
  showAgainWho: (who: string) => `Pokaż znowu: ${who}`,
  changedMeanwhile:
    "Nie zapisano, bo w międzyczasie coś się tu zmieniło. Sprawdź jeszcze raz.",
  nameRefused: "Tego imienia nie można użyć. Spróbuj innego.",
  groupCannotBeEmpty:
    "Nie można odłączyć od grupy wszystkich twarzy. Ukryj tę grupę albo przenieś twarze do kogoś innego.",

  sameNameTitle: (name: string) => `${name} – czy to ta sama osoba?`,
  sameNameExplanation: (name: string) => `Jest już ktoś o imieniu ${name}.`,
  mergeWarning:
    "Jeśli to ta sama osoba, wszystkie jej twarze zostaną połączone. Tego nie można cofnąć.",
  samePerson: "Tak, to ta sama osoba",
  samePersonWith: (photos: string) => `To ta osoba (${photos})`,
  otherPerson: (name: string) => `Nie, to ktoś inny o imieniu ${name}`,
  faceOf: (name: string) => `Twarz: ${name}`,
  isHidden: "ukryta osoba",

  person: "Osoba",
  personGone: "Tej osoby już tu nie ma",
  personGoneExplanation:
    "Ta osoba została usunięta lub połączona z inną albo zmieniła się jej grupa. Żadne zdjęcia ani filmy nie zostały usunięte.",
  toPeople: "Przejdź do wszystkich osób",
  personHidden: "Osoba ukryta na liście.",
  whoIsThis: "Kto to jest?",
  rename: "Zmień imię",
  renameTitle: (name: string) => `Zmiana imienia: ${name}`,
  merge: "Połącz z inną osobą",
  mergeTitle: (name: string) => `Kto jest tą samą osobą co ${name}?`,
  mergeHint: (name: string) =>
    `Twarze zostaną połączone pod imieniem ${name}. Wcześniej pojawi się jeszcze jedno pytanie.`,
  mergeSure: (name: string, other: string) =>
    `Czy ${name} i ${other} to ta sama osoba?`,
  mergeExplanation: (name: string) =>
    `Wszystkie twarze zostaną połączone pod imieniem ${name}. Tego nie można cofnąć.`,
  merged: (name: string) => `Twarze połączono pod imieniem ${name}.`,
  next: "Dalej",
  nobodyWithThatName: "Nikt inny nie ma takiego imienia.",
  hide: "Ukryj",
  personWasHidden: "Ukryto. Ukryte osoby znajdziesz na stronie „Osoby”.",
  personIsShown: "Znów na liście osób.",
  deletePerson: "Usuń osobę",
  deletePersonTitle: (name: string) => `Usunąć osobę: ${name}?`,
  deletePersonExplanation: (name: string) =>
    `Face zapomni tę osobę (${name}) i wszystkie odpowiedzi, które jej dotyczą. Zdjęcia i filmy pozostaną, a twarze mogą znów pojawić się w grupie bez imienia. Tego nie można cofnąć.`,
  personDeleted: (name: string) =>
    `Usunięto osobę: ${name}. Wszystkie zdjęcia i filmy pozostały.`,
  facesHint:
    "Zaznacz twarze, które tu nie pasują, albo potwierdź właściwe. Żeby zmienić główne zdjęcie, zaznacz jedną twarz.",
  noFacesOfPerson: "Do tej osoby nie należy teraz żadna twarz.",
  faceNumber: (number: number) => `Twarz ${String(number)}`,
  photoOfFace: (number: number) => `Zdjęcie z twarzą ${String(number)}`,
  photoOf: "Zdjęcie",
  movieAt: (time: string) => `Film, od ${time}`,
  movieOfFace: (number: number, time: string) =>
    `Film, od ${time}, z twarzą ${String(number)}`,
  fromTime: (time: string) => `od ${time}`,
  allPhotosOf: (name: string, kinds: Kinds = "photos") =>
    `Wszystkie ${NAMES[kinds]}: ${name}`,
  allPhotosOfGroup: (kinds: Kinds = "photos") =>
    `Wszystkie ${NAMES[kinds]} tej grupy`,
  timeTravel: "Podróż w czasie",
  timeTravelOf: (name: string) => `Podróż w czasie: ${name}`,
  timeOrder: "Kolejność w czasie",
  newestFirst: "Od najnowszych",
  oldestFirst: "Od najstarszych",
  timeTravelNewest:
    "Od najnowszego do najstarszego. Zdjęcia i filmy bez daty są na końcu.",
  timeTravelOldest:
    "Od najstarszego do najnowszego. Zdjęcia i filmy bez daty są na końcu.",
  backToPerson: "Wróć do tej osoby",
  noPhotosInTime: "Nie ma tu jeszcze zdjęć ani filmów.",
  confirmed: "✓ Potwierdzona",
  chosenFaces: (count: number) => `Zaznaczone: ${numberOf(count)}`,
  chooseAllFaces: "Zaznacz wszystkie na tej stronie",
  confirmFaces: "Potwierdź",
  mainPicture: "Główne zdjęcie",
  isMainPicture: "★ Główne zdjęcie",
  mainPictureChosen: "To główne zdjęcie ktoś wybrał ręcznie.",
  mainPictureAutomatic: "To główne zdjęcie zostało wybrane automatycznie.",
  useAsMainPicture: "Ustaw jako główne zdjęcie",
  mainPictureChanged:
    "To jest teraz główne zdjęcie. Twarz została potwierdzona.",
  pickAutomatically: "Wybierz automatycznie",
  mainPicturePicked: "Główne zdjęcie znów jest wybierane automatycznie.",
  moveFaces: "Przenieś do innej osoby",
  takeFacesAway: (name: string) => `To nie ${name}`,
  takeOutOfGroup: "Odłącz od tej grupy",
  moveTitle: "Czyje są zaznaczone twarze?",
  move: "Przenieś",
  facesConfirmed: (count: number) => `Potwierdzone twarze: ${numberOf(count)}.`,
  facesMoved: (count: number, name: string) =>
    `Teraz to ${name}: ${counted(count, ["twarz", "twarze", "twarzy"])}.`,
  facesTakenAway: (count: number) => `Odłączone twarze: ${numberOf(count)}.`,
  undone:
    "Cofnięto. Twarz bez imienia może pojawić się znowu dopiero po chwili.",
  cannotUndo:
    "Tego nie można już cofnąć, bo od tego czasu coś się tu zmieniło.",
  facePages: "Strony z twarzami",
  newerFaces: "Nowsze twarze",
  olderFaces: "Starsze twarze",

  questions: "Pytania",
  questionsLink: (open: number) =>
    open > 0 ? `Pytania (${numberOf(open)})` : "Pytania",
  isThis: (name: string) => `Czy to ${name}?`,
  askedFace: "Twarz, o którą chodzi",
  confirmedFaces: (name: string) => `Potwierdzone twarze: ${name}`,
  confirmedFace: (name: string, number: number) =>
    `${name}, potwierdzona twarz ${String(number)}`,
  answers: { yes: "Tak", no: "Nie", "not sure": "Nie wiem" },
  undo: "Cofnij",
  /** Tak, Nie, nie Wiem, ktoś Inny, Cofnij. */
  keys: {
    yes: "T",
    no: "N",
    "not sure": "W",
    someoneElse: "I",
    wholePhoto: "P",
    undo: "C",
  },
  wholePhoto: "Pokaż całe zdjęcie",
  maybe: (name) => `${name}?`,
  someoneElse: "Ktoś inny",
  someoneElseHint:
    "Zacznij pisać, żeby znaleźć kogoś z listy. Imię, którego na niej nie ma, doda nową osobę.",
  someoneElseSimilar: "Najpierw znajdź podobne twarze",
  noFaceToSee:
    "Widać tylko tył głowy albo w ogóle nie widać twarzy? Jeśli to nie ta osoba, wybierz „Nie”, a jeśli ta – „Nie wiem”. Potwierdzenie takiego zdjęcia może prowadzić do błędnych podpowiedzi.",
  useKeys: "Odpowiadaj jednym klawiszem",
  yourAnswer: {
    yes: "Twoja ostatnia odpowiedź: tak.",
    no: "Twoja ostatnia odpowiedź: nie.",
    "not sure": "Twoja ostatnia odpowiedź: nie wiem.",
  },
  yourAnswerWas: (name: string) => `Twoja ostatnia odpowiedź: ${name}.`,
  answerUndone: "Twoja ostatnia odpowiedź została cofnięta.",
  questionClosed: "Poprzednie pytanie jest już nieaktualne.",
  openQuestions: (count: number) =>
    `Pytania bez odpowiedzi: ${numberOf(count)}`,
  noQuestions:
    "Na razie nie ma żadnych pytań. Gdy Face nie będzie mieć pewności, czyja to twarz, pytanie pojawi się tutaj.",
  answersNotSaved:
    "Nie udało się zapisać ostatniej odpowiedzi. Sprawdź, czy aplikacja działa, i odpowiedz jeszcze raz.",
  faceGone: "Tej twarzy lub osoby nie ma już w bibliotece.",

  lookalikes: {
    tab: "Podobne",
    title: "Podobne zdjęcia",
    explanation:
      "W każdej grupie są podobne do siebie zdjęcia albo to samo zdjęcie zapisane kilka razy. Wybierz w każdej ulubione, a raport pokaże pozostałe pliki. Face niczego nie usuwa.",
    whichGroups: "Które grupy",
    show: {
      open: (groups: number) => `Do wyboru (${numberOf(groups)})`,
      decided: (groups: number) => `Wybrane (${numberOf(groups)})`,
      kept: (groups: number) => `Zachowane w całości (${numberOf(groups)})`,
    },
    left: (photos: number) =>
      `Face porównuje jeszcze ${counted(photos, PHOTO)}. Mogą pojawić się kolejne grupy.`,
    nothingFound: "Nie znaleziono podobnych zdjęć.",
    nothing: {
      open: "Nie ma już nic do wyboru.",
      decided: "W żadnej grupie nie wybrano jeszcze ulubionego zdjęcia.",
      kept: "Żadna grupa nie jest zachowana w całości.",
    },
    filesIn: (files: number, photos: number) =>
      `${counted(files, FILE)}, ${counted(photos, PHOTO)}`,
    previousPage: "Poprzednia strona",
    nextPage: "Następna strona",
    toReport: (groups: number) => `Raport (${counted(groups, GROUP)})`,

    groupTitle: "Grupa podobnych zdjęć",
    gone: "Te zdjęcia nie tworzą już grupy. Grupa się zmieniła albo pliki zostały przeniesione lub usunięte.",
    toGroups: "Wszystkie grupy",
    previousGroup: "Poprzednia grupa",
    nextGroup: "Następna grupa",
    nothingNext: "Nie ma już innych grup do wyboru.",
    states: {
      open: "Wybierz ulubione zdjęcie. Możesz zachować też inne.",
      newPhotos:
        "Po wyborze ulubionego zdjęcia doszły do tej grupy inne albo do niej wróciły. Obejrzyj je, a potem potwierdź wybór albo go zmień.",
      newFiles:
        "Ulubione zdjęcie jest teraz zapisane w większej liczbie miejsc niż wtedy, gdy zostało wybrane. Wybierz, który plik zostaje, albo potwierdź ten, który jest teraz zaznaczony.",
      fileGone:
        "Nie ma już pliku ulubionego zdjęcia, który miał zostać. Wybierz inny plik albo potwierdź ten, który jest teraz zaznaczony.",
      severalFavourites:
        "Dwie grupy połączyły się w jedną, więc jest kilka ulubionych zdjęć. Naciśnij „Ulubione” przy tym, które ma być jedyne.",
      favouriteGone:
        "Ulubionego zdjęcia nie ma już w tej grupie. Wybierz inne.",
      decided:
        "Wybrane. Raport zawiera pliki tej grupy, a ulubione jest w nim zaznaczone.",
      kept: "Wszystkie zdjęcia z tej grupy zostają.",
      oneLeft:
        "Oprócz zachowanych zostało tylko jedno zdjęcie, więc nie ma z czego wybierać.",
    },
    openHint:
      "Otwórz zdjęcie, żeby mu się lepiej przyjrzeć. Tam też możesz wybierać.",
    photoNumber: (number: number) => `Zdjęcie ${String(number)}`,
    isNew: "Jeszcze nieobejrzane",
    faces: (count: number) => counted(count, ["twarz", "twarze", "twarzy"]),
    favourite: "Ulubione",
    keepToo: "Zachowaj też",
    buttonFor: (button: string, number: number) =>
      `${button}: zdjęcie ${String(number)}`,
    chosenBy: (by: string | null) =>
      by ? `Wybrane przez: ${by}` : "Wybrane przez osobę z usuniętym kontem",
    whichFile: "Który plik zostaje?",
    keepAll: "Zachowaj wszystkie",
    undoKeepAll: "Cofnij „Zachowaj wszystkie”",
    lookedAtAll: "Wszystkie już obejrzane",
    keptPhotos: "Też zachowane",
    said: {
      favourite: (number: number) =>
        `Zdjęcie ${String(number)} jest teraz ulubione.`,
      noFavourite: "Nie ma już ulubionego zdjęcia.",
      kept: (number: number) => `Zdjęcie ${String(number)} też zostaje.`,
      notKept: (number: number) =>
        `Zdjęcie ${String(number)} nie jest już zachowane.`,
      allKept: "Wszystkie zdjęcia zostają.",
      noneKept: "Zdjęcia nie są już zachowane.",
      file: "Ten plik zostaje.",
    },
    keys: { favourite: "U", keep: "Z" },
    keysHint: "Klawisz U wybiera ulubione, a Z zachowuje też inne zdjęcie.",
    useKeys:
      "Gdy zdjęcie jest otwarte, wybieraj jednym klawiszem: U – ulubione, Z – zachowaj też",

    reportTitle: "Raport o podobnych zdjęciach",
    nothingToReport:
      "W żadnej grupie nie wybrano jeszcze ulubionego zdjęcia, więc raport jest pusty.",
    totals: (groups: number, files: number, others: number, size: string) =>
      `${counted(groups, GROUP)}, ${counted(files, FILE)}. Niezaznaczone: ${counted(others, FILE)}, ${size}.`,
    uploadsAmongThem: (uploads: number) =>
      `W tym dodane w Face: ${numberOf(uploads)}.`,
    checked: (time: string) => `Ostatnie sprawdzenie folderów zdjęć: ${time}`,
    neverChecked: "Foldery zdjęć nie były jeszcze sprawdzane.",
    download: "Pobierz jako plik CSV",
    notesTitle: "Zanim usuniesz pliki",
    notes: {
      nothing: "Face niczego nie usuwa i nie zmienia plików. To tylko lista.",
      uploads:
        "Zdjęcia dodane w Face usuwaj na stronie „Zdjęcia”. Jeśli usuniesz ich pliki z dysku, Face tego nie zauważy.",
      live: "Obok zdjęcia Live Photo jest też plik filmu o tej samej nazwie. Nie ma go na tej liście.",
      after:
        "Gdy usuniesz pliki z folderu zdjęć, Face zauważy to przy następnym sprawdzeniu folderu. Zapyta wtedy właściciela o brakujące zdjęcia.",
    },
    table: "Pliki z grup, w których wybrano ulubione zdjęcie",
    columns: {
      stays: "Zostaje",
      picture: "Podgląd",
      file: "Plik",
      pixels: "Wymiary",
      size: "Rozmiar pliku",
      date: "Data",
    },
    stays: "Tak",
    openFile: (path: string) => `Zobacz: ${path}`,
    deleteInFace: "Dodane w Face. Usuń w Face, a nie na dysku.",
  },

  notFoundTitle: "Nie ma takiej strony",
  notFound: "Pod tym adresem nic nie ma.",
  toPhotos: "Przejdź do zdjęć",
} satisfies Texts;

/** Not used anywhere. It is an error when a text here leaves out a parameter. */
export type Checked = Nothing<Incomplete<typeof pl>>;
