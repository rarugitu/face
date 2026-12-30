import { changePassword, RequestFailed } from "../api";
import { text } from "../text/en";
import { Dialog } from "./Dialog";
import { Field, Form } from "./Form";
import { useMessage } from "./useMessage";
import { NewPasswordFields, readNewPassword } from "./NewPassword";

export function ChangePassword(props: {
  onClose: () => void;
  onLoggedOut: () => void;
}) {
  const showMessage = useMessage();
  return (
    <Dialog title={text.changePassword} onClose={props.onClose}>
      <Form
        button={text.changePassword}
        reasons={{ 403: text.currentPasswordWrong, 422: text.setupRefused }}
        onSend={async (value) => {
          try {
            await changePassword(value("current"), readNewPassword(value));
          } catch (error) {
            if (!(error instanceof RequestFailed) || error.status !== 401)
              throw error;
            props.onLoggedOut();
            return;
          }
          showMessage(text.passwordChanged);
          props.onClose();
        }}
        extraButton={
          <button type="button" onClick={props.onClose}>
            {text.cancel}
          </button>
        }
      >
        <Field
          label={text.currentPassword}
          name="current"
          type="password"
          autoComplete="current-password"
          maxLength={200}
        />
        <NewPasswordFields label={text.newPassword} />
      </Form>
    </Dialog>
  );
}
