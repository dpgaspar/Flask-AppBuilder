import io
import os
import os.path as op
import shutil
import tempfile
import unittest

from flask import Flask
from flask_appbuilder.exceptions import DatabaseException
from flask_appbuilder.filemanager import FileManager, ImageManager
from flask_appbuilder.models.mixins import FileColumn, ImageColumn
from flask_appbuilder.models.sqla.interface import SQLAInterface
from PIL import Image
from sqlalchemy import Column, create_engine, event, ForeignKey, Integer
from sqlalchemy.orm import declarative_base, Session
from werkzeug.datastructures import FileStorage

Base = declarative_base()


class Contract(Base):
    __tablename__ = "contract"
    id = Column(Integer, primary_key=True)
    scan = Column(FileColumn)
    photo = Column(ImageColumn)


class Payment(Base):
    __tablename__ = "payment"
    id = Column(Integer, primary_key=True)
    contract_id = Column(Integer, ForeignKey("contract.id"), nullable=False)


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), (255, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def file_storage(filename, data=None):
    return FileStorage(io.BytesIO(data or png_bytes()), filename=filename)


class FileManagerTestCase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.upload_folder = op.join(self.base, "uploads")
        self.outside_folder = op.join(self.base, "static")
        os.makedirs(self.upload_folder)
        os.makedirs(self.outside_folder)

        self.app = Flask(__name__)
        self.app.config["UPLOAD_FOLDER"] = self.upload_folder + "/"
        self.app.config["IMG_UPLOAD_FOLDER"] = self.upload_folder + "/"
        self.app.config["IMG_UPLOAD_URL"] = "/static/uploads/"
        self.app.config["IMG_SIZE"] = (300, 200, True)
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        shutil.rmtree(self.base, ignore_errors=True)

    def uploaded_files(self):
        return sorted(
            op.relpath(op.join(root, name), self.base)
            for root, _, names in os.walk(self.base)
            for name in names
        )

    def test_file_manager_save_file(self):
        """FileManager: save file keeps the given name"""
        fm = FileManager()
        filename = fm.save_file(file_storage("doc.txt"), "uuid_sep_doc.txt")

        self.assertEqual(filename, "uuid_sep_doc.txt")
        self.assertEqual(self.uploaded_files(), ["uploads/uuid_sep_doc.txt"])

    def test_file_manager_save_file_relative_name(self):
        """FileManager: save file with a relative name stays on the upload folder"""
        fm = FileManager()
        filename = fm.save_file(
            file_storage("doc.txt"), "uuid_sep_../../static/doc.txt"
        )

        self.assertEqual(filename, "uuid_sep_.._.._static_doc.txt")
        self.assertEqual(self.uploaded_files(), ["uploads/" + filename])

    def test_image_manager_save_file(self):
        """ImageManager: save file keeps the given name"""
        im = ImageManager(thumbnail_size=(30, 30, True))
        filename = im.save_file(file_storage("photo.png"), "uuid_sep_photo.png")

        self.assertEqual(filename, "uuid_sep_photo.png")
        self.assertEqual(
            self.uploaded_files(),
            ["uploads/uuid_sep_photo.png", "uploads/uuid_sep_photo_thumb.png"],
        )

    def test_image_manager_save_file_relative_name(self):
        """ImageManager: save file with a relative name stays on the upload folder"""
        im = ImageManager(thumbnail_size=(30, 30, True))
        filename = im.save_file(
            file_storage("photo.png"), "uuid_sep_../../static/new/photo.png"
        )

        self.assertEqual(filename, "uuid_sep_.._.._static_new_photo.png")
        self.assertEqual(
            self.uploaded_files(),
            [
                "uploads/" + filename,
                "uploads/uuid_sep_.._.._static_new_photo_thumb.png",
            ],
        )
        self.assertFalse(op.exists(op.join(self.outside_folder, "new")))

    def test_image_manager_save_file_relative_name_no_size(self):
        """ImageManager: save file with a relative name does not overwrite"""
        existing = op.join(self.outside_folder, "logo.png")
        with open(existing, "wb") as fp:
            fp.write(b"ORIGINAL")

        im = ImageManager()
        im.max_size = None
        filename = im.save_file(
            file_storage("logo.png"), "uuid_sep_../../static/logo.png"
        )

        self.assertEqual(filename, "uuid_sep_.._.._static_logo.png")
        with open(existing, "rb") as fp:
            self.assertEqual(fp.read(), b"ORIGINAL")
        self.assertEqual(
            self.uploaded_files(), ["static/logo.png", "uploads/" + filename]
        )

    def test_image_manager_save_file_absolute_name(self):
        """ImageManager: save file with an absolute name stays on the upload folder"""
        im = ImageManager(thumbnail_size=(30, 30, True))
        filename = im.save_file(
            file_storage("photo.png"),
            "uuid_sep_" + op.join(self.outside_folder, "a.png"),
        )

        self.assertNotIn(os.sep, filename)
        self.assertEqual(
            self.uploaded_files(),
            [
                "uploads/" + filename,
                "uploads/" + filename.replace(".png", "_thumb.png"),
            ],
        )

    def test_get_path(self):
        """FileManager: get path for a file name"""
        fm = FileManager()

        self.assertEqual(
            fm.get_path("uuid_sep_doc.txt"),
            op.join(self.upload_folder, "uuid_sep_doc.txt"),
        )
        self.assertEqual(
            fm.get_path(op.join("sub", "uuid_sep_doc.txt")),
            op.join(self.upload_folder, "sub", "uuid_sep_doc.txt"),
        )

    def test_get_path_outside_base_path(self):
        """FileManager: get path for a file name outside the upload folder"""
        fm = FileManager()

        for filename in (
            "../static/logo.png",
            "uuid_sep_../../../static/logo.png",
            op.join(self.outside_folder, "logo.png"),
        ):
            with self.assertRaises(ValueError):
                fm.get_path(filename)

    def test_delete_file_outside_base_path(self):
        """FileManager: delete a file name outside the upload folder"""
        existing = op.join(self.outside_folder, "logo.png")
        with open(existing, "wb") as fp:
            fp.write(b"ORIGINAL")

        fm = FileManager()
        with self.assertRaises(ValueError):
            fm.delete_file("uuid_sep_../../../static/logo.png")

        self.assertTrue(op.exists(existing))

    def test_image_manager_delete_file_outside_base_path(self):
        """ImageManager: delete a file name outside the upload folder"""
        existing = op.join(self.outside_folder, "logo.png")
        with open(existing, "wb") as fp:
            fp.write(b"ORIGINAL")

        im = ImageManager()
        with self.assertRaises(ValueError):
            im.delete_file("uuid_sep_../../../static/logo.png")

        self.assertTrue(op.exists(existing))

    def create_contracts(self):
        """Contracts 1 to 3 with files, the database refuses to delete 1 and 3"""
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        event.listen(
            engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON")
        )
        Base.metadata.create_all(engine)
        session = Session(engine)
        self.addCleanup(session.close)
        contracts = []
        for i in (1, 2, 3):
            contracts.append(Contract(id=i, scan=f"{i}.txt", photo=f"{i}.png"))
            for name in (f"{i}.txt", f"{i}.png", f"{i}_thumb.png"):
                with open(op.join(self.upload_folder, name), "wb") as fp:
                    fp.write(b"DATA")
        session.add_all(contracts)
        session.commit()
        session.add_all([Payment(contract_id=1), Payment(contract_id=3)])
        session.commit()
        return SQLAInterface(Contract, session=session), contracts

    def test_delete_removes_files(self):
        """SQLAInterface: delete removes the files of the deleted item only"""
        datamodel, contracts = self.create_contracts()

        datamodel.delete(contracts[1])

        self.assertEqual(
            sorted(os.listdir(self.upload_folder)),
            ["1.png", "1.txt", "1_thumb.png", "3.png", "3.txt", "3_thumb.png"],
        )

    def test_delete_refused_keeps_files(self):
        """SQLAInterface: files are kept when the database refuses the delete"""
        datamodel, contracts = self.create_contracts()
        files = os.listdir(self.upload_folder)

        with self.assertRaises(DatabaseException):
            datamodel.delete(contracts[0])
        self.assertEqual(os.listdir(self.upload_folder), files)

        with self.assertRaises(DatabaseException):
            datamodel.delete_all(contracts[1:])
        self.assertEqual(os.listdir(self.upload_folder), files)

    def test_delete_all_removes_files(self):
        """SQLAInterface: delete all goes on when a file can't be removed"""
        datamodel, contracts = self.create_contracts()
        datamodel.session.query(Payment).delete()
        contracts[0].scan = "../outside.txt"
        datamodel.session.commit()

        datamodel.delete_all(contracts)

        self.assertEqual(datamodel.session.query(Contract).count(), 0)
        self.assertEqual(os.listdir(self.upload_folder), ["1.txt"])
