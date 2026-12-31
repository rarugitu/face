import { Link } from "react-router";
import { Page } from "../parts/Page";
import { text } from "../text/en";

/** For family members who open the address of a page that only the owner can use. */
export function OnlyOwnerPage(props: { title: string }) {
  return (
    <Page title={props.title}>
      <p>{text.onlyForOwner}</p>
      <Link to="/">{text.toPhotos}</Link>
    </Page>
  );
}
