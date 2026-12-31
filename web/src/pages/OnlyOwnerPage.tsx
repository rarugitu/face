import { Link } from "react-router";
import { Page } from "../parts/Page";
import { useMayChange } from "../parts/mayChange";
import { text } from "../text/en";

/** For people who open the address of a page that they cannot use. */
export function OnlyOwnerPage(props: { title: string }) {
  const isVisitor = !useMayChange();
  return (
    <Page title={props.title}>
      <p>{isVisitor ? text.needsLogin : text.onlyForOwner}</p>
      <Link to={isVisitor ? "/login" : "/"}>
        {isVisitor ? text.loginButton : text.toPhotos}
      </Link>
    </Page>
  );
}
