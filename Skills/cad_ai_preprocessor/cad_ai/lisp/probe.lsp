;;; CAD AI PREPROCESSOR - authoritative DWG probe (runs inside accoreconsole).
;;;
;;; Writes a UTF-8 TSV file describing the drawing database as AutoCAD
;;; itself sees it.  Read-only: nothing is modified and nothing is saved.
;;;
;;; Constraints learned on AutoCAD 2027 Core Console (verified):
;;;   * SECURELOAD blocks (load ...) from untrusted folders, so this file is
;;;     minified and inlined into the .scr script by Python.
;;;   * backslash escapes inside script-inlined strings break the script
;;;     reader, so this code never uses them: (chr 9) / (chr 10) instead.
;;;   * getpropertyvalue / dumpallproperties / vlax-ename->vla-object are
;;;     unavailable; only entget / tblnext / dictsearch / ssget are used.
;;;
;;; Record types (first field):
;;;   H      sysvar name, value
;;;   LAYER  name color linetype lineweight flags plotflag handle truecolor
;;;   STYLE  name font bigfont flags height handle
;;;   LTYPE  name handle
;;;   BLOCK  name flags xrefpath base entity_count type_histogram handle
;;;   LAYOUT name taborder handle device paper stylesheet paper_w paper_h units rotation plot_type
;;;   E      handle type layout layer
;;;   T      handle type text
;;;   A      parent_handle handle tag value layer
;;;   I      handle blockname insert sx sy sz rotation_rad normal layer layout
;;;   ERR    message
;;;   END    total_entities

(defun cadai:s (x)
  (cond ((null x) "")
        ((= (type x) 'STR)
         (vl-string-translate (strcat (chr 9) (chr 10) (chr 13)) "   " x))
        ((= (type x) 'INT) (itoa x))
        ((= (type x) 'REAL) (rtos x 2 16))
        (T (vl-princ-to-string x))))

(defun cadai:pt (p)
  (if (and p (listp p))
    (strcat (cadai:s (car p)) "," (cadai:s (cadr p)) ","
            (cadai:s (if (caddr p) (caddr p) 0.0)))
    ""))

(defun cadai:w (lst / r)
  (setq r (cadai:s (car lst)))
  (foreach x (cdr lst) (setq r (strcat r (chr 9) (cadai:s x))))
  (write-line r cadai:f))

(defun cadai:g (code ed) (cdr (assoc code ed)))

(defun cadai:mtext (ed / s)
  (setq s "")
  (foreach pr ed (if (= (car pr) 3) (setq s (strcat s (cdr pr)))))
  (strcat s (if (cadai:g 1 ed) (cadai:g 1 ed) "")))

(defun cadai:hist-add (key hist / pr)
  (if (setq pr (assoc key hist))
    (subst (cons key (1+ (cdr pr))) pr hist)
    (cons (cons key 1) hist)))

(defun cadai:hist-str (hist / r)
  (setq r "")
  (foreach pr hist
    (setq r (strcat r (if (= r "") "" ";") (car pr) "=" (itoa (cdr pr)))))
  r)

(defun cadai:header ( / v val)
  (foreach v '("DWGNAME" "DWGPREFIX" "ACADVER" "INSUNITS" "MEASUREMENT"
               "LUNITS" "LUPREC" "AUNITS" "INSBASE" "EXTMIN" "EXTMAX"
               "LIMMIN" "LIMMAX" "DIMSCALE" "DIMLFAC" "LTSCALE" "DWGCODEPAGE"
               "TDCREATE" "TDUPDATE" "PROXYGRAPHICS" "PSTYLEMODE" "TILEMODE"
               "CANNOSCALE" "CANNOSCALEVALUE" "XLOADCTL" "MIRRTEXT"
               "FONTALT" "PDMODE")
    (setq val (getvar v))
    (cadai:w (list "H" v (if (and val (listp val)) (cadai:pt val) val)))))

(defun cadai:tables ( / r ed o)
  (setq r (tblnext "LAYER" T))
  (while r
    (setq o (tblobjname "LAYER" (cadai:g 2 r)) ed (if o (entget o) nil))
    (cadai:w (list "LAYER" (cadai:g 2 r) (cadai:g 62 r) (cadai:g 6 r)
                   (cadai:g 370 ed) (cadai:g 70 r) (cadai:g 290 ed)
                   (cadai:g 5 ed) (cadai:g 420 ed)))
    (setq r (tblnext "LAYER")))
  (setq r (tblnext "STYLE" T))
  (while r
    (setq o (tblobjname "STYLE" (cadai:g 2 r)) ed (if o (entget o) nil))
    (cadai:w (list "STYLE" (cadai:g 2 r) (cadai:g 3 r) (cadai:g 4 r)
                   (cadai:g 70 r) (cadai:g 40 r) (cadai:g 5 ed)))
    (setq r (tblnext "STYLE")))
  (setq r (tblnext "LTYPE" T))
  (while r
    (setq o (tblobjname "LTYPE" (cadai:g 2 r)) ed (if o (entget o) nil))
    (cadai:w (list "LTYPE" (cadai:g 2 r) (cadai:g 5 ed)))
    (setq r (tblnext "LTYPE"))))

(defun cadai:blocks ( / r e n hist ed bo)
  (setq r (tblnext "BLOCK" T))
  (while r
    (setq n 0 hist nil e (cadai:g -2 r))
    (while e
      (setq ed (entget e))
      ;; an empty block's first entity can be its ENDBLK marker - not content
      (if (and ed (/= (cadai:g 0 ed) "ENDBLK"))
        (progn (setq n (1+ n))
               (setq hist (cadai:hist-add (cadai:g 0 ed) hist))))
      (setq e (entnext e)))
    (setq bo (tblobjname "BLOCK" (cadai:g 2 r)))
    (cadai:w (list "BLOCK" (cadai:g 2 r) (cadai:g 70 r) (cadai:g 1 r)
                   (cadai:pt (cadai:g 10 r)) n (cadai:hist-str hist)
                   (if bo (cadai:g 5 (entget bo)) "")))
    (setq r (tblnext "BLOCK"))))

;; The layout name is the ACAD_LAYOUT dictionary key (group 3): on the LAYOUT
;; object itself (assoc 1) returns the PLOTSETTINGS page-setup name first.
(defun cadai:layouts ( / d pr ed key)
  (setq d (dictsearch (namedobjdict) "ACAD_LAYOUT"))
  (foreach pr d
    (if (= (car pr) 3) (setq key (cdr pr)))
    (if (= (car pr) 350)
      (progn
        (setq ed (entget (cdr pr)))
        (cadai:w (list "LAYOUT" key (cadai:g 71 ed) (cadai:g 5 ed)
                       (cadai:g 2 ed) (cadai:g 4 ed) (cadai:g 7 ed)
                       (cadai:g 44 ed) (cadai:g 45 ed) (cadai:g 72 ed)
                       (cadai:g 73 ed) (cadai:g 74 ed)))))))

(defun cadai:attribs (en parent / e ed)
  (setq e (entnext en))
  (while (and e (setq ed (entget e)) (= (cadai:g 0 ed) "ATTRIB"))
    (cadai:w (list "A" parent (cadai:g 5 ed) (cadai:g 2 ed) (cadai:g 1 ed)
                   (cadai:g 8 ed)))
    (setq e (entnext e))))

(defun cadai:entities ( / ss i en ed typ h lay)
  (setq ss (ssget "_X") i 0)
  (if ss
    (while (< i (sslength ss))
      (setq en (ssname ss i) ed (entget en)
            typ (cadai:g 0 ed) h (cadai:g 5 ed)
            lay (cadai:g 410 ed))
      (if (null lay) (setq lay (if (= 1 (cadai:g 67 ed)) "*PAPER*" "Model")))
      (cadai:w (list "E" h typ lay (cadai:g 8 ed)))
      (cond
        ((member typ '("TEXT" "ATTDEF"))
         (cadai:w (list "T" h typ (cadai:g 1 ed))))
        ((= typ "MTEXT")
         (cadai:w (list "T" h typ (cadai:mtext ed))))
        ((= typ "DIMENSION")
         (cadai:w (list "T" h typ (cadai:g 1 ed))))
        ((= typ "MULTILEADER")
         (cadai:w (list "T" h typ (cadai:g 304 ed))))
        ((= typ "INSERT")
         (cadai:w (list "I" h (cadai:g 2 ed) (cadai:pt (cadai:g 10 ed))
                        (cadai:g 41 ed) (cadai:g 42 ed) (cadai:g 43 ed)
                        (cadai:g 50 ed) (cadai:pt (cadai:g 210 ed))
                        (cadai:g 8 ed) lay))
         (if (= 1 (cadai:g 66 ed)) (cadai:attribs en h))))
      (setq i (1+ i))))
  (cadai:w (list "END" (if ss (sslength ss) 0))))

(defun cadai:probe ()
  (cadai:w (list "BEGIN" "cadai-probe" "1"))
  (cadai:header)
  (cadai:tables)
  (cadai:blocks)
  (cadai:layouts)
  (cadai:entities))

(defun cadai:run (outpath / res)
  (setq cadai:f (open outpath "w" "utf8"))
  (setq res (vl-catch-all-apply 'cadai:probe nil))
  (if (vl-catch-all-error-p res)
    (cadai:w (list "ERR" (vl-catch-all-error-message res))))
  (close cadai:f)
  (princ))
