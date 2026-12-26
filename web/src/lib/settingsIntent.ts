/** In-pane Settings intent carried independently of the Main location. */
export interface SettingsIntent {
  search: string;
  hash: string;
  unavailable?: string;
}
