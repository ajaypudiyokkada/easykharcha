export type TeamMember = {
  id: number;
  user_id: number;
  name: string;
  /** Masked except the last 4 digits — the server never sends the full number back. */
  mobile: string;
  role: string;
  /** Orders & Kitchen: the Owner's per-person switch (Owner and Manager always have Kitchen access). */
  can_use_kitchen: boolean;
  /** Open orders: may cancel sent items and bill and take payment (Owner and Manager always can). */
  can_take_payment?: boolean;
  /** Null if this person has never logged in. */
  last_login_at: string | null;
  added_at: string;
};
