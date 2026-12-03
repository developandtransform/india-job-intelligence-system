export class SheetError extends Error {
  constructor(public code: "missing_tab" | "sheets_unavailable" | "sheets_forbidden" | "bad_credentials", message: string, public status = 502) {
    super(message);
  }
}
