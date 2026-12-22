export default function ErrorBox({ error }) {
  if (!error) return null;
  return (
    <div className="errorbox" role="alert">
      <strong>{error.status ? `Error ${error.status}` : "Error"}</strong>
      <p>{error.message}</p>
    </div>
  );
}
