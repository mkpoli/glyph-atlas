-- A doubt about a crop's cut (`basis = 'cut'`, from `atlas review cut-suspects`) is given on a box: a
-- crop cut again loses it, as a crop whose form it was doubted under does (0023).
DROP TRIGGER IF EXISTS suspects_cut;
CREATE TRIGGER suspects_cut AFTER UPDATE OF cut ON crops WHEN NEW.cut <> OLD.cut BEGIN
  DELETE FROM suspects WHERE crop = NEW.id AND basis IN ('form', 'cut');
END;
